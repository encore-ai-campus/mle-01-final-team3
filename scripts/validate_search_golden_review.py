"""검색셋 Chrome 검수 다운로드 JSONL을 검증한다."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any


def load(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError(f"JSON 객체가 아님: {path}:{line_no}")
        rows.append(row)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Chrome에서 다운로드한 전체 검수 기록")
    parser.add_argument("--candidate", help="비교할 100건 후보 원장")
    parser.add_argument("--min-approved", type=int, default=0)
    parser.add_argument("--expected-count", type=int, default=100)
    args = parser.parse_args()
    path = Path(args.input).expanduser().resolve()
    rows = load(path)
    errors: list[str] = []
    ids = [str(r.get("id", r.get("case_id", ""))) for r in rows]
    if len(rows) != args.expected_count:
        errors.append(f"레코드 수 {len(rows)}건; 기대 {args.expected_count}건")
    if any(not x for x in ids) or len(set(ids)) != len(ids):
        errors.append("ID 누락 또는 중복")
    allowed = {"APPROVED", "HOLD", "REJECT", "DRAFT"}
    for i, row in enumerate(rows, 1):
        state = row.get("reviewStatus", row.get("status"))
        if state not in allowed:
            errors.append(f"{i}: 잘못된 검수 상태 {state!r}")
        if state == "APPROVED":
            review = row.get("review") or {}
            if not (review.get("reviewed_at") or row.get("reviewedAt")):
                errors.append(f"{i}: APPROVED인데 reviewed_at 누락")
            if not (row.get("requiredEvidence") or row.get("required_evidence_units") or row.get("answer", {}).get("relevant_chunk_ids")):
                errors.append(f"{i}: APPROVED인데 필수 근거 누락")
        if state == "HOLD":
            review = row.get("review") or {}
            opinion = review.get("review_note") or row.get("reviewNote") or row.get("review_notes")
            if not str(opinion or "").strip():
                errors.append(f"{i}: HOLD인데 검수의견 누락")
    if args.candidate:
        candidate_rows = load(Path(args.candidate).expanduser().resolve())
        candidate_ids = {str(r.get("id", r.get("case_id", ""))) for r in candidate_rows}
        unknown = sorted(set(ids) - candidate_ids)
        if unknown:
            errors.append(f"후보 원장에 없는 ID: {', '.join(unknown[:10])}")
    counts = Counter(row.get("reviewStatus", row.get("status")) for row in rows)
    result = {"input": str(path), "count": len(rows), "statusCounts": dict(counts), "approved": counts["APPROVED"], "passed": not errors, "errors": errors}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)
    if counts["APPROVED"] < args.min_approved:
        print(f"승인 {counts['APPROVED']}건이 최소 기준 {args.min_approved}건보다 적습니다.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
