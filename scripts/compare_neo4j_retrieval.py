"""Compare old fused and official VectorCypherRetriever+BM25 on identical inputs.

Only retrieval is measured; no model API calls or changes to labels. Output
contains IDs, metrics and observed paths, not document bodies or credentials.
"""
import argparse
from datetime import date, datetime, timezone
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv

from scripts.score_search_eval_40 import EVAL_PATH, score_case
from src.retrieval.bm25_retriever import file_sha256
from src.retrieval.graph_expansion import graph_expander_from_env
from src.retrieval.search_evidence import EvidenceSearchService
from src.supervisor.retrieval_evidence import retrieval_request
from src.supervisor.review_jobs import ReviewJob


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index-version", required=True)
    parser.add_argument("--eval-path", type=Path, default=EVAL_PATH)
    parser.add_argument("--as-of-date", default="2026-12-11")
    parser.add_argument("--legal-strategy", default="guarded_v8")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--local", action="store_true", help="use only NEO4J_LOCAL_* and kgeval")
    parser.add_argument("--fair-timing", action="store_true",
                        help="warm up both services on the first case (not recorded) and alternate run order per case")
    parser.add_argument("--case-category", action="store_true",
                        help="use each case's product_category (ad-copy sets) instead of GENERAL_FOOD")
    args = parser.parse_args()
    load_dotenv(args.env_file, override=False)
    if args.local:
        for suffix in ("URI", "USER", "PASSWORD"):
            value = os.environ.get("NEO4J_LOCAL_" + suffix)
            if not value:
                raise ValueError("missing local Neo4j configuration: " + suffix)
            os.environ["SEARCH_GRAPH_NEO4J_" + suffix] = value
        os.environ["SEARCH_GRAPH_NEO4J_DATABASE"] = "kgeval"
    if args.out.exists():
        raise ValueError("output already exists; choose a new file")
    cases = [json.loads(line) for line in args.eval_path.read_text(encoding="utf-8").splitlines()
             if line.strip() and json.loads(line).get("record_type") == "search_evaluation_case"]
    if args.limit:
        cases = cases[:args.limit]
    if not cases:
        raise ValueError("no evaluation cases")
    services, init = {}, {}
    for mode in ("fused", "neo4j_fused"):
        started = time.perf_counter()
        service = EvidenceSearchService(retriever=mode, graph=graph_expander_from_env(),
                                        legal_strategy=args.legal_strategy)
        if services:
            service._encoders.update(services["fused"]._encoders)  # same frozen encoder, no second model load
        service.initialize(args.index_version)
        services[mode] = service
        init[mode] = round(time.perf_counter() - started, 3)
    def make_request(case):
        job = ReviewJob(schemaVersion="1.0", runId=f"compare-{case['case_id']}", reviewId="compare",
            stage="AI_SCREENING", title="검색 비교", channel="DETAIL_PAGE", text=case["query"],
            productCategory=case.get("product_category") or "GENERAL_FOOD" if args.case_category else "GENERAL_FOOD")
        return retrieval_request(job, date.fromisoformat(args.as_of_date))

    if args.fair_timing:  # 첫 호출의 준비 비용(캐시·연결)이 한쪽에만 실리지 않게 둘 다 한 번 돌리고 버린다
        for service in services.values():
            service.search_evidence(make_request(cases[0]))
    rows = []
    for count, case in enumerate(cases, 1):
        request = make_request(case)
        row = {"caseId": case["case_id"], "split": case.get("split")}
        order = list(services.items())
        if args.fair_timing and count % 2 == 0:  # 먼저 돈 쪽이 데운 캐시를 나중 쪽이 쓰는 편향을 번갈아 상쇄한다
            order.reverse()
        row["order"] = [mode for mode, _ in order]
        for mode, service in order:
            started = time.perf_counter()
            result = service.search_evidence(request).model_dump(mode="json")
            row[mode] = {"status": result["status"], "seconds": round(time.perf_counter()-started, 3),
                "failure": result["failure"], "ids": [r["chunkId"] for r in result["results"]],
                "score": score_case(case, result),
                "paths": [p for r in result["results"] for p in r.get("evidencePaths", [])],
                "graphAdded": sum(bool(r.get("supportingSources")) for r in result["results"])}
        row["sameIdsAndOrder"] = row["fused"]["ids"] == row["neo4j_fused"]["ids"]
        rows.append(row)
        print(f"{count}/{len(cases)} identical={row['sameIdsAndOrder']}", flush=True)
    summary = {mode: {"failed": sum(r[mode]["status"] in ("FAILED", "PARTIAL") for r in rows),
        "strictHit5": sum(r[mode]["score"]["strict"]["Hit@5"] for r in rows),
        "strictHit10": sum(r[mode]["score"]["strict"]["Hit@10"] for r in rows),
        "meanSeconds": round(sum(r[mode]["seconds"] for r in rows)/len(rows), 3),
        "graphAdded": sum(r[mode]["graphAdded"] for r in rows)} for mode in services}
    summary["identical"] = sum(r["sameIdsAndOrder"] for r in rows)
    summary["lostStrictHit5"] = [r["caseId"] for r in rows if r["fused"]["score"]["strict"]["Hit@5"]
                               and not r["neo4j_fused"]["score"]["strict"]["Hit@5"]]
    summary["gainedStrictHit5"] = [r["caseId"] for r in rows if not r["fused"]["score"]["strict"]["Hit@5"]
                                 and r["neo4j_fused"]["score"]["strict"]["Hit@5"]]
    report = {"createdAt": datetime.now(timezone.utc).isoformat(), "indexVersion": args.index_version,
        "evalSha256": file_sha256(args.eval_path), "asOfDate": args.as_of_date,
        "legalStrategy": args.legal_strategy, "n": len(rows), "initSeconds": init,
        "evalPath": args.eval_path.name, "caseCategory": args.case_category, "fairTiming": args.fair_timing,
        "note": "retrieval only; same scorer for both retrievers (strict = relevant_chunk_ids)",
        "summary": summary, "rows": rows}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    for service in services.values():
        if service.graph:
            service.graph.close()
        for bundle in service._bundles.values():
            semantic = getattr(bundle.retriever, "dense", None)
            if getattr(semantic, "driver", None):
                semantic.driver.close()
    if any(summary[mode]["failed"] for mode in services):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
