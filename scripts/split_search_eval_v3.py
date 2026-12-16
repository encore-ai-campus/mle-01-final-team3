"""평가셋 v3(107건)를 공식 지표용 광고 문구 48건과 보조 점검용 50건으로 나눈다. 원본 파일은 바꾸지 않는다.

- 공식 지표 search_eval_ad_48.jsonl: 광고문구_검색골든셋_v1 위반 48건. 입력이 광고 원문 그대로라 서비스 입력과 같다.
  (골든셋이 100건으로 늘어 공식 지표는 scripts/build_search_eval_ad.py가 만드는 search_eval_ad_68.jsonl로 대체됨)
- 보조 점검 search_eval_aux_50.jsonl: search_candidates_100_approved 중 법령 조문·고시·별표·해설서·사례집·처분 사례
  40건(S0001–S0040)과 제품 사실 10건. 질문형 입력이라 부품 점검(조항 찾기, 인정번호 조회)으로만 쓴다.
- 제거: 복수 근거 검색 9건(S0082·0084·0086·0088·0090·0092·0094·0096·0100). 광고 원문이 없고, 법령 정답이
  9건 모두 고시 제1조(목적)로 기계적으로 정해져 판정과 관계가 없다(S0041–S0066 제외와 같은 이유).

  uv run python -m scripts.split_search_eval_v3
"""
from __future__ import annotations

import json

from src.retrieval.bm25_retriever import ROOT, file_sha256

EVAL_DIR = ROOT / "data" / "data_evaluation"
SOURCE = EVAL_DIR / "search_eval_v3_107.jsonl"
AD_OUT = EVAL_DIR / "search_eval_ad_48.jsonl"
AUX_OUT = EVAL_DIR / "search_eval_aux_50.jsonl"
DROP_QUERY_TYPE = "복수 근거 검색"
DROP_REASON = "광고 원문 없음 + 법령 정답이 고시 제1조(목적)로 기계적으로 정해짐"


def _write(path, name, rows, purpose, extra):
    meta = {"record_type": "metadata", "name": name, "caseCount": len(rows), "purpose": purpose,
            "source": {"path": SOURCE.relative_to(ROOT).as_posix(), "sha256": file_sha256(SOURCE)}, **extra}
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in [meta, *rows]), encoding="utf-8")
    print(path.relative_to(ROOT).as_posix(), len(rows))


def main() -> int:
    for out in (AD_OUT, AUX_OUT):
        if out.exists():
            raise FileExistsError(out)
    rows = [r for r in map(json.loads, SOURCE.open(encoding="utf-8"))
            if r.get("record_type") == "search_evaluation_case"]
    ads = [r for r in rows if r["case_id"].startswith("AG-")]
    dropped = [r["case_id"] for r in rows if not r["case_id"].startswith("AG-") and r["query_type"] == DROP_QUERY_TYPE]
    aux = [r for r in rows if not r["case_id"].startswith("AG-") and r["query_type"] != DROP_QUERY_TYPE]
    if (len(ads), len(aux), len(dropped)) != (48, 50, 9):
        raise ValueError(f"건수가 예상과 다름: 광고 {len(ads)}, 보조 {len(aux)}, 제거 {len(dropped)}")

    _write(AD_OUT, "search_eval_ad_48", ads, "공식 지표: 광고 문구 입력 검색", {"origin": "광고문구_검색골든셋_v1.jsonl 위반 건"})
    _write(AUX_OUT, "search_eval_aux_50", aux, "보조 점검: 조항 찾기·인정번호 조회 (공식 지표에 넣지 않음)",
           {"origin": "search_candidates_100_approved.jsonl S0001–S0040 + 제품 사실",
            "dropped": {"caseIds": dropped, "reason": DROP_REASON}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
