"""Check legacy L01-L06/L08-L10 legal recall after a GPU index build.

This checks search results, not whether the legacy violation labels are legally
approved. It uses the original ad text, GENERAL_FOOD, no filters and topK=5.

Two levels are reported separately:
- code: a top-5 legal result whose allowedCodes contain the expected code
- row: the exact annex 1 row defining that code (single-code row in
  data/agent_contract/annex1_violation_codes.json). Its rank is also read up
  to DIAGNOSTIC_DEPTH, so a miss shows how far away the row was.
Samples with the same ad copy (L04/L05) are counted once in the unique metrics.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
from pathlib import Path

from scripts.eval_provenance import group_duplicates, rank_metrics, run_provenance
from src.data_chunking.chunk_store import ROOT
from src.retrieval.legal_query_expansion import STRATEGY_VERSION, legal_queries
from src.retrieval.search_evidence import EvidenceSearchService
from src.supervisor.fixed_review import FixedSearchResult
from src.supervisor.retrieval_evidence import retrieval_request, search_from_retrieval
from src.supervisor.review_jobs import ReviewJob
from src.supervisor.violation_codes import ANNEX1_CODE_MAP, load_annex1_codes


LABEL_PATH = ROOT / "data/data_evaluation/검색_평가셋_위반라벨_10건.jsonl"
OUT_PATH = ROOT / "data/data_evaluation/retrieval_poc_runs/label_recall_after_gpu.json"
LEGACY_IDS = {f"L{i:02d}" for i in range(1, 7)} | {"L08", "L09", "L10"}
TOP_K = 5
DIAGNOSTIC_DEPTH = 100  # = RERANK_DEPTH: the first TOP_K results are identical to a topK=5 request


def code_rows(codes: dict[str, list[str]]) -> dict[str, str]:
    """Violation code -> the annex 1 row chunk defining exactly that one code."""
    rows: dict[str, list[str]] = {}
    for chunk_id, row_codes in codes.items():
        if len(row_codes) == 1:
            rows.setdefault(row_codes[0], []).append(chunk_id)
    return {code: ids[0] for code, ids in rows.items() if len(ids) == 1}


def summarize_case(case: dict, search: FixedSearchResult, target_row: str | None = None) -> dict:
    laws = [row for row in search.results if row.evidence_type == "LEGAL_PROVISION"]
    top = laws[:TOP_K]
    code = case["violation_type_code"]
    row_rank = next((i for i, row in enumerate(laws, 1) if row.chunk_id == target_row), None)
    return {
        "sample_id": case["sample_id"], "expected_code_candidate": code,
        "code_supported": any(code in row.allowed_codes for row in top),
        "code_support_rank": next((i for i, row in enumerate(top, 1) if code in row.allowed_codes), None),
        "exact_target_chunk": target_row,
        "exact_target_hit": None if target_row is None else row_rank is not None and row_rank <= TOP_K,
        "exact_target_rank": row_rank,
        "top5": [{"chunk_id": row.chunk_id, "allowed_codes": row.allowed_codes} for row in top],
    }


def summarize_metrics(rows: list[dict], duplicates: dict[str, list[str]]) -> dict:
    unique = [row for row in rows if row["sample_id"] in duplicates]
    def metrics(selected):
        return {"code": rank_metrics(row["code_support_rank"] for row in selected),
                "row": rank_metrics(row["exact_target_rank"] for row in selected if row["exact_target_chunk"])}
    return {"samples": metrics(rows), "unique_ad_copy": metrics(unique),
            "duplicate_groups": {k: v for k, v in duplicates.items() if len(v) > 1}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index-version", required=True)
    parser.add_argument("--retriever", choices=("dense", "fused"), default="fused")
    parser.add_argument("--as-of-date", default="2026-12-02")
    parser.add_argument("--label-path", type=Path, default=LABEL_PATH)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    args = parser.parse_args(argv)
    as_of = date.fromisoformat(args.as_of_date)
    service = EvidenceSearchService(retriever=args.retriever)
    service.initialize(args.index_version)
    with args.label_path.open(encoding="utf-8") as source:
        cases = [item for item in map(json.loads, source) if item.get("sample_id") in LEGACY_IDS]
    if {item["sample_id"] for item in cases} != LEGACY_IDS:
        parser.error("L01-L06, L08-L10 evaluation cases are required")
    cases.sort(key=lambda item: item["sample_id"])
    codes = load_annex1_codes()
    targets = code_rows(codes)
    rows, index_version = [], None
    for case in cases:
        job = ReviewJob.model_validate({
            "schemaVersion": "1.0", "runId": "label-check-" + case["sample_id"], "reviewId": "label-check",
            "stage": "AI_SCREENING", "title": "광고 원문 검색 검증", "productCategory": "GENERAL_FOOD",
            "channel": "DETAIL_PAGE", "mainIngredients": [], "text": case["advertisement_copy"], "attachments": [],
        })
        request = retrieval_request(job, as_of)
        request["topK"]["LEGAL_PROVISION"] = DIAGNOSTIC_DEPTH
        response = service.search_evidence(request)
        fixed = search_from_retrieval(response.model_dump(mode="json"), job, annex1_codes=codes)
        row = summarize_case(case, fixed, targets.get(case["violation_type_code"]))
        index_version = index_version or response.indexVersion
        row.update(search_status=response.status, index_version=response.indexVersion,
                   derived_queries=[vars(query) for query in legal_queries(job.text, job.product_category)])
        rows.append(row)
    duplicates = group_duplicates(cases, "sample_id", "advertisement_copy")
    passed = all(row["code_supported"] for row in rows) and all(
        row["exact_target_hit"] for row in rows if row["sample_id"] in {"L08", "L09"})
    report = {"run_at": datetime.now(timezone.utc).isoformat(), "retriever": args.retriever,
              "strategy": STRATEGY_VERSION, "as_of_date": args.as_of_date, "passed": passed,
              "provenance": run_provenance(index_version=index_version, files={
                  "labels": args.label_path, "annex1_code_map": ANNEX1_CODE_MAP}),
              "metrics": summarize_metrics(rows, duplicates),
              "note": "검색 근거 후보 도달 검사이며 위반 정답 라벨 승인이 아님. "
                      "정답 코드·행은 확장 규칙 설계에 쓰인 표본이라 일반화 근거가 아님", "cases": rows}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for row in rows:
        print(f"{row['sample_id']}: code={row['code_supported']} rank={row['code_support_rank']} "
              f"row={row['exact_target_rank']}")
    print(json.dumps(report["metrics"], ensure_ascii=False))
    print(args.out)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
