"""검색 평가셋 v2(83건)를 만든다. 원본 파일은 바꾸지 않는다.

구성 (모두 사람 검수 APPROVED):
- search_candidates_100_approved.jsonl 중 S0001–S0040 (기존 검수 40건)과 S0081–S0100 (제품 사실·복수 근거 19건)
- 광고문구_검색골든셋_v1.jsonl 중 위반 24건 (정상 광고 6건은 정답 근거가 없어 검색 지표에서 뺀다)
뺀 것: S0041–S0080 38건. 질의가 "문서 X, 위치 단서 제1조…" 형식이거나 정답이 위반사례 앞 번호 레코드(광고 위반이 아님)라
       질의만으로 정답을 특정할 수 없다 (docs/experiments/search_eval_100_rerank_2026-12-15.md).

광고 문구 골든셋은 정답 청크(법 제8조 해당 호 + 시행령 별표1 행)를 각각 필수 근거 단위로 둔다.

  uv run python -m scripts.build_search_eval_v2
"""
from __future__ import annotations

import json

from src.retrieval.bm25_retriever import ROOT, file_sha256

EVAL_DIR = ROOT / "data" / "data_evaluation"
BASE = EVAL_DIR / "search_candidates_100_approved.jsonl"
AD_GOLD = EVAL_DIR / "광고문구_검색골든셋_v1.jsonl"
OUT = EVAL_DIR / "search_eval_v3_107.jsonl"
AD_QUERY_TYPE = "광고 문구"


def _number(case_id: str) -> int:
    return int(case_id[1:])


def main() -> int:
    if OUT.exists():
        raise FileExistsError(OUT)
    base = [json.loads(line) for line in BASE.open(encoding="utf-8") if line.strip()]
    kept = [dict(r, evalSource="search_candidates_100_approved") for r in base
            if _number(r["case_id"]) <= 40 or _number(r["case_id"]) > 80]
    ads = []
    for row in (json.loads(line) for line in AD_GOLD.open(encoding="utf-8") if line.strip()):
        if (row.get("review") or {}).get("status") != "APPROVED":
            raise ValueError(f"{row['case_id']} is not APPROVED")
        ids = row["answer"].get("relevant_chunk_ids") or []
        if not row.get("is_violation") or not ids:
            continue
        ads.append({
            **row, "query_type": AD_QUERY_TYPE, "productCategory": row.get("product_category"),
            "status": "APPROVED", "evalSource": "광고문구_검색골든셋_v1",
            "required_evidence_units": [{"evidence_id": f"{row['case_id']}-E{i:02d}", "relevant_chunk_ids": [cid],
                                         "allowed_answer_chunk_ids": []} for i, cid in enumerate(ids, 1)],
        })
    rows = [*kept, *ads]
    meta = {"record_type": "metadata", "name": "search_eval_v3_107", "caseCount": len(rows),
            "sources": {BASE.name: {"sha256": file_sha256(BASE), "kept": len(kept),
                                    "dropped": "S0041–S0080 (질의로 정답 특정 불가)"},
                        AD_GOLD.name: {"sha256": file_sha256(AD_GOLD), "kept": len(ads),
                                       "dropped": "정상 광고 12건 (정답 근거 없음)"}}}
    OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in [meta, *rows]), encoding="utf-8")
    print(OUT, len(kept), "+", len(ads), "=", len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
