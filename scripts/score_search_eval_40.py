"""검색 평가셋 40건(v2)으로 현재 운영 검색기의 잠정 검색 기준선을 측정·저장한다.

검색: review_worker --search live와 같은 초기화(fused, guarded_v8, .env 그래프 확장, IN_FORCE)로
      src.retrieval.search_evidence를 부르고 응답 원문을 표본별로 저장한다 (scripts/capture_initial_search.py 재사용).
채점: scripts/run_retrieval_poc.judge()의 strict(relevant_chunk_ids)·lenient(+allowed_answer_chunk_ids·인용문 포함).
      순위는 검색 응답 results의 순서(법령 → 그래프 짝 조항 → 참고 사례)다. 판정 모델이 보는 순서와 같다.
입력 두 가지:
  query   - 평가셋의 질의문을 claim.text로 보낸다 (기존 평가 코드의 질의 기준, 40개 서로 다른 입력)
  ad_copy - 광고 원문을 claim.text로 보낸다 (운영 워커가 실제로 보내는 입력, 서로 다른 입력은 5개)

  uv run python -m scripts.score_search_eval_40 --index-version <색인> --as-of-date 2026-12-05 \
      --out-dir data/data_evaluation/search_baseline/<실행이름>

이 결과는 CoT·ReAct A/B/C/D 공통 최초 검색(capture_initial_search.py, 판정 평가셋 기준)과 다른 산출물이다.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timezone
import json
import logging
from pathlib import Path
from types import SimpleNamespace

from scripts.capture_initial_search import capture, search_config, start_service
from scripts.eval_provenance import run_provenance
from scripts.run_retrieval_poc import K_VALUES, judge, load_cases
from src.retrieval.bm25_retriever import ROOT, file_sha256
from src.retrieval.search_snapshot import write_jsonl
from src.supervisor.retrieval_evidence import retrieval_request
from src.supervisor.review_jobs import ReviewJob

EVAL_PATH = ROOT / "data" / "data_evaluation" / "검색_평가셋_40건_v2.jsonl"
REPORT_PATH = ROOT / "docs" / "검색_평가셋_40건_검수보고서.md"
VARIANTS = {"query": "query", "ad_copy": "advertisement_copy"}
STATUS_LABEL = "잠정 검색 기준선 (PROVISIONAL)"


def review_state(eval_path: Path, report_path: Path) -> dict:
    """파일의 승인 표시와 검수 보고서의 승인 전 문구를 함께 남긴다. 상태를 고치지 않는다."""
    with eval_path.open(encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    meta = next((r for r in rows if r.get("record_type") == "metadata"), {})
    cases = [r for r in rows if r.get("record_type") == "search_evaluation_case"]
    report = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
    pending = [line.strip() for line in report.splitlines() if "승인 전" in line or "잔여 요건" in line]
    return {
        "fileCaseStatuses": sorted({c.get("status") for c in cases}),
        "fileReviewStatuses": sorted({(c.get("review") or {}).get("review_status") for c in cases}),
        "fileIndependentReviewer": meta.get("independent_reviewer"), "fileReviewedAt": meta.get("reviewed_at"),
        "fileSchemaVersion": meta.get("schema_version"), "fileIndexSnapshot": meta.get("index_snapshot"),
        "reportPath": str(report_path.relative_to(ROOT)) if report_path.is_file() else None,
        "reportPendingLines": pending,
        "mismatch": bool(pending) and any(c.get("status") == "APPROVED" for c in cases),
        "label": STATUS_LABEL,
        "note": "파일은 40건 모두 APPROVED이나 검수 보고서는 독립 검수자 승인 전이라고 적혀 있다. "
                "검수 상태를 확인하기 전까지 이 점수는 잠정 검색 기준선이다.",
    }


def score_case(case: dict, response: dict) -> dict:
    results = response["results"]
    hits = [SimpleNamespace(chunk_id=item["chunkId"], text=item["quote"], rank=rank)
            for rank, item in enumerate(results, 1)]
    units = case.get("required_evidence_units") or [{"evidence_id": case["case_id"] + "-E01", **case["answer"]}]
    unit_scores = []
    for unit in units:
        pseudo = {"answer": {"relevant_chunk_ids": unit.get("relevant_chunk_ids") or [],
                             "allowed_answer_chunk_ids": unit.get("allowed_answer_chunk_ids") or [],
                             # 인용문은 사례 단위 필드다. 단위가 하나일 때만 그 단위의 인용문으로 쓴다
                             "citation": case["answer"].get("citation") if len(units) == 1 else None}}
        verdict = judge(hits, pseudo)
        matched = {cid: {"reasons": reasons, "rank": next(h.rank for h in hits if h.chunk_id == cid),
                         "evidenceType": next(r["evidenceType"] for r in results if r["chunkId"] == cid),
                         "graphPair": bool(next(r for r in results if r["chunkId"] == cid).get("supportingSources"))}
                   for cid, reasons in verdict["match_reasons"].items()}
        unit_scores.append({"evidenceId": unit.get("evidence_id"), "strictFirstRank": verdict["strict_first_rank"],
                            "lenientFirstRank": verdict["lenient_first_rank"], "matched": matched})
    out = {"resultCount": len(results), "units": unit_scores}
    for mode, key in (("strict", "strictFirstRank"), ("lenient", "lenientFirstRank")):
        ranks = [u[key] for u in unit_scores]
        out[mode] = {**{f"Hit@{k}": int(any(r is not None and r <= k for r in ranks)) for k in K_VALUES},
                     **{f"Recall@{k}": sum(r is not None and r <= k for r in ranks) / len(ranks) for k in K_VALUES}}
    return out


def summarize(rows: list[dict]) -> dict:
    """비율마다 분자·분모를 같이 남긴다. Recall@k는 사례별 필수 근거 단위 재현율의 평균(매크로)이다."""
    def block(items):
        n = len(items)
        out = {"n": n}
        for mode in ("strict", "lenient"):
            out[mode] = {}
            for k in K_VALUES:
                hit = sum(r["score"][mode][f"Hit@{k}"] for r in items)
                recall = sum(r["score"][mode][f"Recall@{k}"] for r in items)
                out[mode][f"Hit@{k}"] = {"hits": hit, "n": n, "rate": round(hit / n, 4) if n else None}
                out[mode][f"Recall@{k}"] = {"sum": round(recall, 4), "n": n, "rate": round(recall / n, 4) if n else None}
        return out

    by = lambda key: {name: block([r for r in rows if r[key] == name]) for name in sorted({r[key] for r in rows})}
    return {"all": block(rows), "bySplit": by("split"), "byGroup": by("groupId"),
            "distinctInputs": len({r["claimText"] for r in rows}),
            "searchStatus": {s: sum(r["status"] == s for r in rows) for s in sorted({r["status"] for r in rows})},
            "graphStatus": {s: sum(r["graph"] == s for r in rows) for s in sorted({r["graph"] for r in rows})},
            "repeatIdentical": sum(bool(r["repeatIdentical"]) for r in rows)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--eval-path", type=Path, default=EVAL_PATH)
    parser.add_argument("--report-path", type=Path, default=REPORT_PATH)
    parser.add_argument("--index-version", required=True, help="재현을 위해 색인 버전을 명시한다")
    parser.add_argument("--as-of-date", required=True, help="검색 기준일 (IN_FORCE). 표본마다 같은 값을 쓴다")
    parser.add_argument("--product-category", default="GENERAL_FOOD",
                        help="평가셋에 제품 분류가 없어 모든 표본에 같은 값을 쓴다")
    parser.add_argument("--variant", choices=sorted(VARIANTS), action="append")
    parser.add_argument("--legal-strategy", choices=("guarded_v8", "v7.1"), default="guarded_v8")
    parser.add_argument("--no-graph", action="store_true")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    as_of = date.fromisoformat(args.as_of_date)
    variants = args.variant or ["query", "ad_copy"]
    cases = load_cases("all", args.eval_path)
    review = review_state(args.eval_path, args.report_path)

    service, trace, init_seconds = start_service(args.index_version, args.legal_strategy, not args.no_graph,
                                                 args.env_file)
    config = search_config(service, legal_strategy=args.legal_strategy, requested_index=args.index_version,
                           init_seconds=init_seconds)
    records, rows = [], []
    for variant in variants:
        for case in cases:
            text = case[VARIANTS[variant]]
            job = ReviewJob.model_validate({
                "schemaVersion": "1.0", "runId": f"search40-{variant}-{case['case_id']}", "reviewId": "search40",
                "stage": "AI_SCREENING", "title": "검색 평가셋 40건", "productCategory": args.product_category,
                "channel": "DETAIL_PAGE", "mainIngredients": [], "text": text, "attachments": []})
            request = retrieval_request(job, as_of)
            record = capture(service, trace, case["case_id"], request, smoke=False, repeat_check=True,
                             record_type="search_eval_40",
                             extra={"variant": variant, "split": case["split"], "groupId": case["group_id"],
                                    "provisionalBaseline": True})
            record["score"] = score_case(case, record["response"])
            records.append(record)
            rows.append({"variant": variant, "caseId": case["case_id"], "split": case["split"],
                         "groupId": case["group_id"], "claimText": text, "status": record["response"]["status"],
                         "graph": record["trace"]["graph"]["status"], "repeatIdentical": record["repeatIdentical"],
                         "score": record["score"]})
            s = record["score"]
            print(variant, case["case_id"], record["response"]["status"], "results=", s["resultCount"],
                  "strict=", s["units"][0]["strictFirstRank"], "lenient=", s["units"][0]["lenientFirstRank"],
                  "graph=", rows[-1]["graph"], flush=True)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    results_path = args.out_dir / "search_results.jsonl"
    write_jsonl(results_path, records)
    summary = {
        "artifact": "search_eval_40_provisional_baseline", "status": STATUS_LABEL,
        "notOfficial": "검수 상태 확인 전 잠정 기준선. CoT·ReAct A/B/C/D 공통 최초 검색 결과가 아니다.",
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reviewState": review,
        "evalSet": {"path": str(args.eval_path.relative_to(ROOT)), "sha256": file_sha256(args.eval_path),
                    "caseCount": len(cases), "caseIds": [c["case_id"] for c in cases]},
        "request": {"asOfDate": args.as_of_date, "datePolicy": "IN_FORCE", "productCategory": args.product_category,
                    "variants": {v: VARIANTS[v] for v in variants}},
        "search": config,
        "scoring": {"code": "scripts/run_retrieval_poc.py judge()", "kValues": list(K_VALUES),
                    "rankingOrder": "응답 results 순서 (LEGAL_PROVISION topK 5 → 그래프 짝 조항 → REFERENCE_CASE topK 3)",
                    "strict": "relevant_chunk_ids가 top-k에 있음",
                    "lenient": "strict 또는 allowed_answer_chunk_ids 또는 청크 본문(공백 제거)에 정답 인용문 포함",
                    "recall": "사례별 required_evidence_units 중 top-k에서 찾은 비율의 평균. 현재 모든 사례가 1단위라 Hit와 같다",
                    "limitations": [
                        "운영 응답은 대상별 topK(법령 5, 사례 3)에 그래프 짝 조항을 더한 길이라 Hit@10은 응답 전체를 뜻한다",
                        "참고 사례가 정답인 사례(G05 strict)는 법령 뒤에 오므로 Hit@1~5에서 구조적으로 불리하다",
                        "ad_copy 입력은 서로 다른 문구가 5개라 같은 그룹 8건이 같은 결과를 공유한다",
                        "평가셋에 제품 분류가 없어 모든 표본을 같은 분류로 보냈다",
                        "평가셋 정답 청크 ID는 2026-12-03 청크(1c53c80c) 기준으로 만들어졌다. 현재 청크에 모두 존재함을 확인했다"]},
        "provenance": run_provenance(index_version=service._default_version,
                                     files={"eval": args.eval_path, "review_report": args.report_path}),
        "outputs": {"search_results.jsonl": file_sha256(results_path)},
        "summary": {v: summarize([r for r in rows if r["variant"] == v]) for v in variants},
    }
    scores_path = args.out_dir / "scores.json"
    if scores_path.exists():
        raise FileExistsError(scores_path)
    scores_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    for v in variants:
        a = summary["summary"][v]["all"]
        print(v, {m: {k: f"{a[m][k]['hits']}/{a[m][k]['n']}" for k in ("Hit@1", "Hit@3", "Hit@5", "Hit@10")}
                  for m in ("strict", "lenient")})
    print(scores_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
