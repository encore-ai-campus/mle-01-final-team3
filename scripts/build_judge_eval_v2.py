"""광고문구 검색골든셋 v2(사람 검수 60건)를 measure_review_retry 입력·정답 형식으로 바꾼다."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "data/data_evaluation/광고문구_검색골든셋_v2.jsonl"
OUT = ROOT / "tmp/experiments/judge_v2_60"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gold", type=Path, default=GOLD)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--as-of-date", default="2026-12-22")  # 검색 측정과 같은 기준일
    args = parser.parse_args()

    rows = [json.loads(line) for line in args.gold.read_text(encoding="utf-8").splitlines() if line.strip()]
    inputs, answers = [], []
    for row in rows:
        if (row.get("review") or {}).get("status") != "APPROVED":
            raise SystemExit(f"검수 안 된 표본: {row['case_id']}")
        violation = bool(row["is_violation"])
        codes = [row["violation_type_code"], *(row.get("additional_violation_codes") or [])] if violation else []
        inputs.append({
            "id": row["case_id"],
            "text": row["advertisement_copy"],
            "productCategory": row["product_category"],
            "recognitionNo": None,  # 골든셋 v2에는 인정번호가 없다
            "asOfDate": args.as_of_date,
        })
        answers.append({
            "id": row["case_id"],
            "decision": "UNSUITABLE" if violation else "SUITABLE",
            "codes": [c for c in codes if c],
            "lawIds": (row.get("answer") or {}).get("relevant_chunk_ids") or [],
            "text": row["advertisement_copy"],
        })

    args.out.mkdir(parents=True, exist_ok=True)
    for name, data in (("input.jsonl", inputs), ("answer.jsonl", answers)):
        (args.out / name).write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in data), encoding="utf-8")
    suitable = sum(a["decision"] == "SUITABLE" for a in answers)
    print(f"{len(inputs)}건 (부적합 {len(inputs) - suitable}, 적합 {suitable}) → {args.out}")


if __name__ == "__main__":
    main()