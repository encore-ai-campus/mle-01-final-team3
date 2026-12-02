"""Check legacy L01-L06/L08-L10 legal recall after a GPU index build.

This checks search results, not whether the legacy violation labels are legally
approved. It uses the original ad text, GENERAL_FOOD, no filters and topK=5.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
from pathlib import Path

from src.data_chunking.chunk_store import ROOT
from src.retrieval.legal_query_expansion import STRATEGY_VERSION, legal_queries
from src.retrieval.search_evidence import EvidenceSearchService
from src.supervisor.fixed_review import FixedSearchResult
from src.supervisor.retrieval_evidence import retrieval_request, search_from_retrieval
from src.supervisor.review_jobs import ReviewJob
from src.supervisor.violation_codes import load_annex1_codes


LABEL_PATH = ROOT / "data/data_evaluation/검색_평가셋_위반라벨_10건.jsonl"
OUT_PATH = ROOT / "data/data_evaluation/retrieval_poc_runs/label_recall_after_gpu.json"
LEGACY_IDS = {f"L{i:02d}" for i in range(1, 7)} | {"L08", "L09", "L10"}
EXACT_ROWS = {"L08": "426e03491e10c123:B001:R034", "L09": "426e03491e10c123:B001:R037"}


def summarize_case(case: dict, search: FixedSearchResult) -> dict:
    laws = [row for row in search.results if row.evidence_type == "LEGAL_PROVISION"][:5]
    code = case["violation_type_code"]
    target = EXACT_ROWS.get(case["sample_id"])
    return {
        "sample_id": case["sample_id"], "expected_code_candidate": code,
        "code_supported": any(code in row.allowed_codes for row in laws),
        "code_support_rank": next((i for i, row in enumerate(laws, 1) if code in row.allowed_codes), None),
        "exact_target_chunk": target,
        "exact_target_hit": None if target is None else any(row.chunk_id == target for row in laws),
        "top5": [{"chunk_id": row.chunk_id, "allowed_codes": row.allowed_codes} for row in laws],
    }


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
    codes = load_annex1_codes()
    rows = []
    for case in sorted(cases, key=lambda item: item["sample_id"]):
        job = ReviewJob.model_validate({
            "schemaVersion": "1.0", "runId": "label-check-" + case["sample_id"], "reviewId": "label-check",
            "stage": "AI_SCREENING", "title": "광고 원문 검색 검증", "productCategory": "GENERAL_FOOD",
            "channel": "DETAIL_PAGE", "mainIngredients": [], "text": case["advertisement_copy"], "attachments": [],
        })
        request = retrieval_request(job, as_of)
        response = service.search_evidence(request)
        fixed = search_from_retrieval(response.model_dump(mode="json"), job, annex1_codes=codes)
        row = summarize_case(case, fixed)
        row.update(search_status=response.status, index_version=response.indexVersion,
                   derived_queries=[vars(query) for query in legal_queries(job.text, job.product_category)])
        rows.append(row)
    passed = all(row["code_supported"] for row in rows) and all(
        row["exact_target_hit"] for row in rows if row["sample_id"] in EXACT_ROWS)
    report = {"run_at": datetime.now(timezone.utc).isoformat(), "retriever": args.retriever,
              "strategy": STRATEGY_VERSION, "as_of_date": args.as_of_date, "passed": passed,
              "note": "검색 근거 후보 도달 검사이며 위반 정답 라벨 승인이 아님", "cases": rows}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for row in rows:
        print(f"{row['sample_id']}: code={row['code_supported']} rank={row['code_support_rank']} "
              f"exact={row['exact_target_hit']}")
    print(args.out)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
