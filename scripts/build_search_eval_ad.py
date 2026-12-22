"""광고 문구 공식 검색 평가셋을 만든다. 원본 골든셋은 바꾸지 않는다.

광고문구_검색골든셋_v1.jsonl 중 사람 검수(APPROVED)를 마친 위반 광고만 넣는다.
정상 광고는 반드시 찾아야 할 근거(relevant_chunk_ids)가 없어 검색 지표에서 뺀다.
정답 청크(법 제8조 해당 호 + 시행령 별표1 행)는 각각 필수 근거 단위로 둔다 (build_search_eval_v2와 같은 방식).

  uv run python -m scripts.build_search_eval_ad            # search_eval_ad_<건수>.jsonl
  uv run python -m scripts.build_search_eval_ad --tag v2   # search_eval_ad_<건수>_v2.jsonl (골든셋을 고친 뒤 새 판)
  uv run python -m scripts.build_search_eval_ad --gold 광고문구_검색골든셋_v2.jsonl --prefix search_eval_new
      # 신규 골든셋으로 만든다 → search_eval_new_<건수>.jsonl (기존 평가셋과 이름이 겹치지 않게)
"""
from __future__ import annotations

import argparse
import json

from src.retrieval.bm25_retriever import ROOT, file_sha256

EVAL_DIR = ROOT / "data" / "data_evaluation"
AD_GOLD = EVAL_DIR / "광고문구_검색골든셋_v1.jsonl"
AD_QUERY_TYPE = "광고 문구"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", help="파일 이름 뒤에 붙일 판 이름 (기존 결과가 가리키는 파일을 덮어쓰지 않게)")
    parser.add_argument("--gold", default=AD_GOLD.name, help="data/data_evaluation 안의 골든셋 파일 이름 (기본 v1)")
    parser.add_argument("--prefix", default="search_eval_ad", help="만들 파일 이름 앞부분")
    args = parser.parse_args()
    ad_gold = EVAL_DIR / args.gold
    gold = [json.loads(line) for line in ad_gold.open(encoding="utf-8") if line.strip()]
    ads, normal = [], []
    for row in gold:
        if (row.get("review") or {}).get("status") != "APPROVED":
            raise ValueError(f"{row['case_id']} is not APPROVED")
        ids = row["answer"].get("relevant_chunk_ids") or []
        if not row.get("is_violation"):
            if ids:
                raise ValueError(f"{row['case_id']}: 정상 광고에 필수 근거가 있음")
            normal.append(row["case_id"])
            continue
        if not ids:
            raise ValueError(f"{row['case_id']}: 위반 광고에 필수 근거가 없음")
        ads.append({
            **row, "query_type": AD_QUERY_TYPE, "productCategory": row.get("product_category"),
            "status": "APPROVED", "evalSource": ad_gold.stem,
            "required_evidence_units": [{"evidence_id": f"{row['case_id']}-E{i:02d}", "relevant_chunk_ids": [cid],
                                         "allowed_answer_chunk_ids": []} for i, cid in enumerate(ids, 1)],
        })
    out = EVAL_DIR / f"{args.prefix}_{len(ads)}{'_' + args.tag if args.tag else ''}.jsonl"
    if out.exists():
        raise FileExistsError(out)
    meta = {"record_type": "metadata", "name": out.stem, "caseCount": len(ads),
            "purpose": "공식 지표: 광고 문구 검색",
            "sources": {ad_gold.name: {"sha256": file_sha256(ad_gold), "rows": len(gold), "kept": len(ads),
                                       "dropped": normal,
                                       "droppedReason": "정상 광고 (반드시 찾아야 할 근거 없음)"}}}
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in [meta, *ads]), encoding="utf-8")
    print(out, len(ads), "건 (정상", len(normal), "건 제외)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
