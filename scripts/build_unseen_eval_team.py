"""팀원이 쓴 광고 문구(CSV 양식)를 미사용 평가셋 형식(골든셋 v2 필드)으로 바꾼다.

검색 규칙을 모르는 팀원이 쓴 문구를 AI 초안 세트(광고문구_미사용평가셋_v1.jsonl)와 따로 재기 위한 것이다.
양식과 작성 안내는 docs/평가/팀원작성_광고문구_안내.md에 있다.

- 정답 칸(정답_판정·정답_대표코드·정답_추가코드)은 검수자가 측정 전에 채운다. 비어 있으면 멈춘다.
- 정답 조항은 대표 코드의 법 제8조제1항 해당 호 + 시행령 별표 1 해당 행이다.
  추가 코드의 조항은 허용 근거(allowed)에 넣는다(골든셋 v2와 같은 방식).
- 기존 평가셋·AI 초안 세트와 문구가 비슷한지 검사한다. CP07 test_only는 읽지 않는다.
- 만든 파일은 review가 비어 있다. 검수 화면에서 승인해야 측정 스크립트가 돈다.

  uv run python -m scripts.build_unseen_eval_team --input data/data_evaluation/팀원작성_광고문구_양식_<아이디>.csv
"""
from __future__ import annotations

import argparse
import csv
import difflib
import json
from collections import Counter
from pathlib import Path

from scripts.build_unseen_eval_v1 import ANNEX, EVAL_DIR, LAW, OUT as AI_SET, ROOT, SIMILAR, _chunk_texts, _norm, existing_copies


CATEGORY = {"일반식품": "GENERAL_FOOD", "어린이기호식품": "CHILDREN_PREFERRED_FOOD", "건강기능식품": "HEALTH_FUNCTIONAL_FOOD"}
DECISION = {"부적합": True, "적합": False}
# 위반 코드 → 시행령 별표 1 행 (청크 ID 끝자리). 법 제8조제1항 호는 코드 앞 숫자.
ANNEX_ROW = {
    "1-가": "R003", "1-나": "R004", "1-다": "R005", "1-라": "R006",
    "2-가": "R008", "2-나": "R009", "2-다": "R010", "2-라": "R011", "3": "R012",
    "4-가": "R018", "4-나": "R019", "4-다": "R020", "4-라": "R021", "4-마": "R022",
    "5-가": "R024", "5-나": "R025", "5-다": "R026", "5-라": "R027", "5-마": "R028", "5-바": "R029",
    "5-사": "R030", "5-아": "R031", "5-자": "R032", "5-차": "R033", "5-카": "R034",
    "6": "R035", "7-가": "R037", "7-나": "R038", "8-가": "R040", "8-나": "R041",
}
PRESERVATIVE = "bc579008458506dd:A002:I003:M002"  # 5-카: 부당 광고 기준 고시의 보존료 무첨가 예시


def code_chunks(code: str) -> list[str]:
    if code not in ANNEX_ROW:
        raise SystemExit(f"모르는 위반 코드: {code}")
    item = int(code.split("-")[0])
    return [f"{LAW}:I{item:03d}", f"{ANNEX}:{ANNEX_ROW[code]}"]


def _split(value: str) -> list[str]:
    return [v.strip() for v in (value or "").replace("，", ",").split(",") if v.strip()]


def build(path: Path, prefix: str) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        raw = [r for r in csv.DictReader(f) if (r.get("광고문구") or "").strip()]
    if not raw:
        raise SystemExit("광고 문구가 적힌 행이 없음")
    plans, need = [], {LAW, ANNEX}
    for r in raw:
        no = r.get("번호") or "?"
        cat = CATEGORY.get((r.get("제품종류") or "").replace(" ", ""))
        if not cat:
            raise SystemExit(f"{no}번: 제품종류는 {list(CATEGORY)} 중 하나")
        decision = (r.get("정답_판정") or "").strip()
        if decision not in DECISION:
            raise SystemExit(f"{no}번: 정답_판정이 비었거나 잘못됨 (부적합/적합). 검수자가 측정 전에 채워야 함")
        code = (r.get("정답_대표코드") or "").strip() or None
        extra = _split(r.get("정답_추가코드"))
        if DECISION[decision] != (code is not None):
            raise SystemExit(f"{no}번: 부적합이면 대표코드가 있어야 하고, 적합이면 비워야 함")
        relevant = code_chunks(code) if code else []
        allowed = ([LAW, ANNEX] + [c for e in extra for c in code_chunks(e)]
                   + ([PRESERVATIVE] if "5-카" in [code, *extra] else [])) if code else []
        need |= set(relevant) | set(allowed)
        plans.append((r, cat, code, extra, relevant, list(dict.fromkeys(allowed))))
    texts = _chunk_texts(need)
    rows = []
    for i, (r, cat, code, extra, relevant, allowed) in enumerate(plans, 1):
        copy = r["광고문구"].strip()
        rows.append({
            "record_type": "search_evaluation_case", "case_id": f"{prefix}-{i:04d}",
            "advertisement_copy": copy, "query": copy, "product_category": cat,
            "product_facts": {"name": (r.get("제품명") or "").strip(), "ingredients": _split(r.get("원재료")), "note": cat},
            "is_violation": code is not None, "violation_type_code": code,
            "additional_violation_codes": extra, "expression_style": None, "cue_level": None,
            "source_kind": "TEAM_WRITTEN", "style_reference": None,
            "answer": {
                "relevant_chunk_ids": relevant,
                "relevant_chunk_texts": [{"chunk_id": c, "text": texts[c]} for c in relevant],
                "allowed_answer_chunk_ids": allowed,
                "allowed_answer_chunk_texts": [{"chunk_id": c, "text": texts[c]} for c in allowed],
            },
            "rationale": (r.get("정답_메모") or "").strip(),
            "writer_intent": (r.get("작성의도") or "").strip(), "writer_note": (r.get("메모") or "").strip(),
            "author": (r.get("작성자") or "").strip() or "팀원", "review": None,
        })
    return rows


def overlap(rows: list[dict]) -> list[dict]:
    pool = existing_copies()
    if AI_SET.exists():
        pool += [(json.loads(l)["advertisement_copy"], f"{AI_SET.name}:{json.loads(l)['case_id']}")
                 for l in AI_SET.read_text(encoding="utf-8").splitlines() if l.strip()]
    flagged = []
    for row in rows:
        mine = _norm(row["advertisement_copy"])
        best = max(((difflib.SequenceMatcher(None, mine, _norm(t)).ratio(), t, w) for t, w in pool), default=(0, "", ""))
        if best[0] >= SIMILAR:
            flagged.append({"case_id": row["case_id"], "copy": row["advertisement_copy"],
                            "similarity": round(best[0], 3), "closest": best[1], "where": best[2]})
    return flagged


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path, help="정답 칸까지 채운 CSV 양식")
    parser.add_argument("--output", type=Path, help="기본: data/data_evaluation/광고문구_미사용평가셋_팀원_<입력 이름>.jsonl")
    parser.add_argument("--prefix", default="AG-U1T", help="case_id 앞부분 (작성자마다 다르게: AG-U1T-A 등)")
    parser.add_argument("--force", action="store_true", help="검수 전 파일을 덮어쓸 때만")
    args = parser.parse_args()
    out = args.output or EVAL_DIR / f"광고문구_미사용평가셋_팀원_{args.input.stem.replace('팀원작성_광고문구_양식_', '')}.jsonl"
    if out.exists() and not args.force:
        raise SystemExit(f"{out.name}이 이미 있음. 검수 기록을 덮어쓰지 않도록 멈춤 (--force)")
    rows = build(args.input, args.prefix)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    flagged = overlap(rows)
    report = out.with_name(out.stem + "_중복검사.json")
    report.write_text(json.dumps({"threshold": SIMILAR, "flagged": flagged}, ensure_ascii=False, indent=1), encoding="utf-8")
    viol = sum(r["is_violation"] for r in rows)
    shown = out.relative_to(ROOT).as_posix() if out.is_relative_to(ROOT) else str(out)
    print(f"{shown}: {len(rows)}건 (부적합 {viol}, 적합 {len(rows) - viol})")
    print("제품 종류:", dict(Counter(r["product_category"] for r in rows)))
    print("대표 코드:", dict(Counter(r["violation_type_code"] for r in rows)))
    print(f"중복 검사: 비슷함 {len(flagged)}건 → {report.name}")
    print("다음: uv run python scripts/review_ad_golden_html.py --input", shown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
