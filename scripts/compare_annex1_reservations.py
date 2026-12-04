"""한 번 적재한 모델로 전용 54행을 검색하고 저장된 후보로 J=2/3을 비교한다."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path
from statistics import median
import sys
import time
from types import SimpleNamespace

from scripts.run_retrieval_poc import EVAL_PATH, load_cases
from scripts.verify_ad_copy_retrieval import evidence_metrics
from src.retrieval import search_evidence as search_module
from src.retrieval.legal_query_expansion import STRATEGY_VERSION
from src.retrieval.search_evidence import initialize_search, reserve_judgment_hits, _legal_citation
from src.supervisor.retrieval_evidence import retrieval_request
from src.supervisor.review_jobs import ReviewJob
from src.supervisor.violation_codes import allowed_codes, load_annex1_codes


def compare(snapshot: list[dict], slots: int) -> dict:
    records, occupancy = [], Counter()
    by_code = defaultdict(lambda: [0, 0])
    for row in snapshot:
        original = [SimpleNamespace(chunk_id=x["chunk_id"]) for x in row["original_law"]]
        judgment = [SimpleNamespace(chunk_id=x["chunk_id"]) for x in row["judgment_law"]]
        codes_by_id = {x["chunk_id"]: x["allowedCodes"]
                       for x in row["original_law"] + row["judgment_law"]}
        selected, reserved = reserve_judgment_hits(
            original, judgment, k=5, slots=slots,
            codes_for_hit=lambda hit: codes_by_id[hit.chunk_id])
        ids = [hit.chunk_id for hit in selected]
        codes = set().union(*(codes_by_id[cid] for cid in ids)) if ids else set()
        supported = row["code"] in codes if row["code"] else None
        gold_hit = all(g in ids for g in row["gold_ids"]) if row["gold_ids"] else None
        record = {"id": row["id"], "decision": row["decision"], "code": row["code"],
                  "code_supported": supported, "gold_hit": gold_hit,
                  "returned_law": [{"chunk_id": cid, "allowedCodes": codes_by_id[cid]} for cid in ids],
                  "reserved_chunk_ids": reserved,
                  "gold": {g: {"final": ids.index(g) + 1 if g in ids else None,
                               "subset": row["judgment_ids"].index(g) + 1 if g in row["judgment_ids"] else None}
                           for g in row["gold_ids"]}}
        records.append(record)
        for cid in ids:
            occupancy[cid.split(":", 1)[0]] += 1
        if row["code"]:
            by_code[row["code"]][0] += supported
            by_code[row["code"]][1] += 1
    unsuitable = [r for r in records if r["code"]]
    exceptions = [r for r in records if r["decision"] == "SUITABLE" and r["gold"]]
    previous = {r["id"] for r in snapshot if r["baseline_supported"]}
    current = {r["id"] for r in unsuitable if r["code_supported"]}
    summary = {
        "reserved_slots": slots, "rows": len(snapshot),
        "code_supported": f"{len(current)}/{len(unsuitable)}",
        "suitable_exception_gold_hit": f"{sum(bool(r['gold_hit']) for r in exceptions)}/{len(exceptions)}",
        "gold_law_rows_in_final_top5": f"{sum(g['final'] is not None for r in records for g in r['gold'].values())}/"
                                       f"{sum(len(r['gold']) for r in records)}",
        "lost_baseline_successes": sorted(previous - current),
        "newly_supported": sorted(current - previous),
        "by_code": {code: f"{ok}/{n}" for code, (ok, n) in sorted(by_code.items())},
        "law_slot_occupancy_by_document": occupancy.most_common(10),
    }
    return {"summary": summary, "records": records}


def regression(service) -> dict:
    cases = load_cases("all", EVAL_PATH)
    cases.append({"case_id": "HONEY", "advertisement_copy": "면역력 강화, 피로회복",
                  "violation_type_code": "3"})
    rows = []
    for case in cases:
        job = ReviewJob.model_validate({"schemaVersion": "1.0", "runId": "verify-" + case["case_id"],
            "reviewId": "verify", "stage": "AI_SCREENING", "title": "광고 원문 검색 검증",
            "productCategory": "GENERAL_FOOD", "channel": "DETAIL_PAGE", "mainIngredients": [],
            "text": case["advertisement_copy"], "attachments": []})
        response = service.search_evidence(retrieval_request(job, date(2026, 12, 2)))
        result = evidence_metrics(response, job, case)
        rows.append({"case_id": case["case_id"], "expected_code_supported": result["expected_code_supported"],
                     "agent_gate": result["agent_gate"]})
    return {"expected_code_cases": sum(r["expected_code_supported"] for r in rows),
            "no_evidence_cases": sum(r["agent_gate"] == "NO_EVIDENCE" for r in rows),
            "n": len(rows), "cases": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--index-version", required=True)
    ap.add_argument("--baseline", type=Path, default=Path("tmp/annex1_recall/after_step1.json"))
    ap.add_argument("--input", type=Path, default=Path("data/data_evaluation/model_train_candidates_v1.jsonl"))
    ap.add_argument("--out", type=Path, default=Path("tmp/annex1_recall/after_step2.json"))
    args = ap.parse_args(argv)
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    rows = {row["id"]: row for row in
            (json.loads(line) for line in args.input.read_text(encoding="utf-8").splitlines() if line.strip())
            if row.get("reviewStatus") == "APPROVED"}
    if set(rows) != {r["id"] for r in baseline["records"]}:
        raise ValueError("baseline IDs do not match approved input")
    service = initialize_search(args.index_version, retriever="fused", graph_expansion=False)
    bundle = service._bundle(args.index_version)
    if len(bundle.judgment_ids) != 54:
        raise ValueError(f"expected 54 judgment rows, found {len(bundle.judgment_ids)}")
    annex1 = load_annex1_codes()
    snapshot = []
    for n, old in enumerate(baseline["records"], 1):
        row = rows[old["id"]]
        started = time.perf_counter()
        with bundle.encoder_lock:
            hits = bundle.retriever.search(row["text"], k=len(bundle.judgment_ids),
                scope="law", as_of_date=row["asOfDate"], date_policy="IN_FORCE", filters={},
                allowed_chunk_ids=bundle.judgment_ids)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        judgment = [{"chunk_id": hit.chunk_id,
                     "allowedCodes": allowed_codes(hit.document_title, _legal_citation(hit.source_span),
                                                   hit.chunk_id, annex1)} for hit in hits]
        snapshot.append({"id": old["id"], "decision": old["decision"], "code": old["code"],
                         "baseline_supported": old["code_supported"],
                         "original_law": old["returned_law"], "judgment_law": judgment,
                         "judgment_ids": [hit.chunk_id for hit in hits],
                         "gold_ids": list(old["gold"]), "search_ms": elapsed_ms})
        print(f"subset {n}/{len(rows)} {elapsed_ms}ms", flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    candidate_path = args.out.with_name(args.out.stem + "_candidates.json")
    candidate_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")
    # From this point on J=2 and J=3 use only the saved ranking snapshot.
    saved = json.loads(candidate_path.read_text(encoding="utf-8"))
    compared = {str(j): compare(saved, j) for j in (2, 3)}
    def quality(j):
        s = compared[str(j)]["summary"]
        return (not s["lost_baseline_successes"],
                int(s["suitable_exception_gold_hit"].split("/")[0]) >= 4,
                int(s["code_supported"].split("/")[0]), -j)
    chosen = max((2, 3), key=quality)
    search_module.JUDGMENT_SLOTS = chosen
    reg = regression(service)
    times = sorted(r["search_ms"] for r in saved)
    result = {"summary": compared[str(chosen)]["summary"] | {
        "search_strategy": STRATEGY_VERSION, "index_version": args.index_version,
        "judgment_search_ms_median": median(times),
        "judgment_search_ms_p95": times[int((len(times) - 1) * .95)],
        "regression": {k: v for k, v in reg.items() if k != "cases"}},
        "chosen_J": chosen, "experiments": {j: x["summary"] for j, x in compared.items()},
        "records": compared[str(chosen)]["records"], "regression_cases": reg["cases"],
        "candidate_snapshot": str(candidate_path)}
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    json.dump(result["summary"], sys.stdout, ensure_ascii=False, indent=1)
    print(flush=True)
    return 0 if (not result["summary"]["lost_baseline_successes"]
                 and int(result["summary"]["code_supported"].split("/")[0]) >= 27
                 and reg["expected_code_cases"] == reg["n"] and reg["no_evidence_cases"] == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
