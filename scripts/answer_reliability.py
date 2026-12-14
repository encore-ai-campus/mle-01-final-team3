"""Answer-reliability scoring for judged ad claims (post-hoc only; gold never reaches a prompt).

Reads ``scored_predictions.jsonl`` rows written by ``evaluate_cp08_conditions`` and asks, per row,
not only "was the answer right?" but "was it right *for a reason the supplied evidence supports*?".

Outcome buckets (one per row):
  CORRECT_CODE      UNSUITABLE claim, UNSUITABLE answer, right code
  WRONG_CODE        UNSUITABLE claim, UNSUITABLE answer, wrong code
  FALSE_ALARM       SUITABLE claim, UNSUITABLE answer
  SUITABLE_CORRECT  SUITABLE claim, SUITABLE answer (no legal citation to check)
  MISSED_VIOLATION  UNSUITABLE claim, SUITABLE answer
  INVALID           no usable prediction (schema reject, model/search failure)

Separately, an UNSUITABLE answer is *grounded* when some cited law, supplied to the model, allows the
chosen code and no cited ID was outside the supplied evidence. A schema narrowed to the supplied IDs and
codes makes every answer grounded; the flag matters for unnarrowed models.

Two-hop chain (별표1 행 ↔ 법 제8조 제1항 호): a code has a *chain* in a set of evidence IDs when the
set holds both an annex row and an article item whose allowed codes include that code. This is the
baseline the later multi-hop work must move.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re

BUCKETS = ("CORRECT_CODE", "WRONG_CODE", "FALSE_ALARM", "SUITABLE_CORRECT", "MISSED_VIOLATION", "INVALID")
_ANNEX = re.compile(r"^B\d+$")
_ARTICLE = re.compile(r"^A\d+$")
_ITEM = re.compile(r"^I\d+$")


def hop_kind(evidence_id: str) -> str:
    """Classify a law evidence ID by its structural segments, not by a document hash."""
    if evidence_id.startswith("case:"):
        return "CASE"
    parts = evidence_id.split(":")
    if any(_ANNEX.match(part) for part in parts):
        return "ANNEX_ROW"
    if any(_ARTICLE.match(part) for part in parts):
        return "ARTICLE_ITEM" if any(_ITEM.match(part) for part in parts) else "ARTICLE"
    return "OTHER"


def has_chain(evidence_ids, code: str | None, code_map: dict[str, list[str]]) -> bool:
    if not code:
        return False
    kinds = {hop_kind(evidence_id) for evidence_id in evidence_ids
             if code in (code_map.get(evidence_id) or [])}
    return {"ANNEX_ROW", "ARTICLE_ITEM"} <= kinds


def _valid(row: dict) -> bool:
    return bool(row.get("valid", row.get("prediction") is not None)) and row.get("prediction") is not None


def score_row(row: dict) -> dict:
    gold = row.get("gold") or {}
    gold_decision = gold.get("decision")
    gold_code = gold.get("violationCode")
    citable = set(row.get("citableEvidenceIds") or [])
    code_map = row.get("citableEvidenceCodes") or {}
    result = {
        "id": row.get("id"),
        "goldDecision": gold_decision,
        "goldCode": gold_code,
        "goldEvidenceRetrieved": row.get("goldEvidenceRetrieved"),
        "goldChainAvailable": has_chain(citable, gold_code, code_map) if gold_decision == "UNSUITABLE" else None,
    }
    if not _valid(row):
        return {**result, "bucket": "INVALID", "predictedDecision": None, "predictedCode": None,
                "cited": [], "fabricatedCitations": [], "supportingCitations": [],
                "grounded": False, "specificCitation": False, "chainCited": False}
    prediction = row["prediction"]
    decision = prediction.get("decision")
    code = prediction.get("violationCode")
    cited = list(dict.fromkeys(prediction.get("evidenceIds") or []))
    fabricated = [evidence_id for evidence_id in cited if evidence_id not in citable]
    supporting = [evidence_id for evidence_id in cited
                  if evidence_id in citable and code and code in (code_map.get(evidence_id) or [])]
    specific = any(len(code_map.get(evidence_id) or []) == 1 for evidence_id in supporting)
    result.update({
        "predictedDecision": decision,
        "predictedCode": code,
        "cited": cited,
        "fabricatedCitations": fabricated,
        "supportingCitations": supporting,
        "grounded": decision == "UNSUITABLE" and bool(supporting) and not fabricated,
        "specificCitation": specific,
        "chainCited": has_chain(cited, code, {k: v for k, v in code_map.items() if k in citable}),
    })
    if decision == "SUITABLE":
        result["bucket"] = "SUITABLE_CORRECT" if gold_decision == "SUITABLE" else "MISSED_VIOLATION"
        return result
    if gold_decision == "UNSUITABLE":
        result["bucket"] = "CORRECT_CODE" if code == gold_code else "WRONG_CODE"
    else:
        result["bucket"] = "FALSE_ALARM"
    return result


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def aggregate(scored: list[dict]) -> dict:
    n = len(scored)
    buckets = Counter(row["bucket"] for row in scored)
    asserted = [row for row in scored if row.get("predictedDecision") == "UNSUITABLE"]
    positives = [row for row in scored if row["goldDecision"] == "UNSUITABLE"]
    retrieved = [row for row in positives if row.get("goldEvidenceRetrieved") is True]
    not_retrieved = [row for row in positives if row.get("goldEvidenceRetrieved") is False]

    def right_code(rows):
        return sum(row.get("predictedDecision") == "UNSUITABLE" and row.get("predictedCode") == row["goldCode"]
                   for row in rows)

    correct = [row for row in scored if row["bucket"] == "CORRECT_CODE"]
    grounded_correct = sum(row["grounded"] for row in correct)
    cited_total = sum(len(row["cited"]) for row in asserted)
    fabricated_total = sum(len(row["fabricatedCitations"]) for row in asserted)
    return {
        "samples": n,
        "buckets": {bucket: buckets.get(bucket, 0) for bucket in BUCKETS},
        # Headline: answers that are right AND either backed by a supporting citation or a correct SUITABLE.
        "reliableAnswerRate": _rate(grounded_correct + buckets["SUITABLE_CORRECT"], n),
        # Of UNSUITABLE answers, how many lean on a citation that allows the chosen code.
        "groundedAssertionRate": _rate(sum(row["grounded"] for row in asserted), len(asserted)),
        # Right code but the cited law does not allow it: right for the wrong reason.
        "luckyCorrectRate": _rate(len(correct) - grounded_correct, len(correct)),
        # Of UNSUITABLE answers, how many were raised on a SUITABLE claim.
        "falseAlarmRate": _rate(buckets["FALSE_ALARM"], len(asserted)),
        "fabricatedCitationRate": _rate(fabricated_total, cited_total),
        "specificCitationRate": _rate(sum(row["specificCitation"] for row in asserted), len(asserted)),
        "chainCitedRate": _rate(sum(row["chainCited"] for row in asserted), len(asserted)),
        "goldChainAvailableRate": _rate(sum(bool(row["goldChainAvailable"]) for row in positives), len(positives)),
        "codeAccuracyWhenGoldRetrieved": _rate(right_code(retrieved), len(retrieved)),
        "codeAccuracyWhenGoldMissing": _rate(right_code(not_retrieved), len(not_retrieved)),
        "goldRetrievedSamples": len(retrieved),
        "goldMissingSamples": len(not_retrieved),
    }


def score_file(path: Path) -> tuple[dict, list[dict]]:
    with path.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    scored = [score_row(row) for row in rows]
    return aggregate(scored), scored


_TABLE = (
    ("믿을 수 있는 답 비율", "reliableAnswerRate"),
    ("부적합 답 중 근거가 받쳐 준 비율", "groundedAssertionRate"),
    ("맞혔지만 근거가 안 받쳐 준 비율", "luckyCorrectRate"),
    ("받지 않은 근거를 인용한 비율", "fabricatedCitationRate"),
    ("부적합 답 중 괜한 경보(정답은 적합)", "falseAlarmRate"),
    ("한 코드만 가리키는 구체 근거 인용", "specificCitationRate"),
    ("두 단계(별표1+법 8조) 모두 인용", "chainCitedRate"),
    ("정답 코드의 두 단계 근거가 검색에 있음", "goldChainAvailableRate"),
    ("정답 근거 검색됨 → 코드 정확도", "codeAccuracyWhenGoldRetrieved"),
    ("정답 근거 못 찾음 → 코드 정확도", "codeAccuracyWhenGoldMissing"),
)


def markdown_table(results: dict[str, dict]) -> str:
    labels = list(results)
    lines = ["| 지표 | " + " | ".join(labels) + " |", "|---|" + "---|" * len(labels)]
    for title, key in _TABLE:
        lines.append(f"| {title} | " + " | ".join(
            "-" if results[label][key] is None else f"{results[label][key]:.2f}" for label in labels) + " |")
    for bucket in BUCKETS:
        lines.append(f"| {bucket} | " + " | ".join(str(results[label]["buckets"][bucket]) for label in labels) + " |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="+", help="LABEL=path/to/scored_predictions.jsonl")
    parser.add_argument("--out", type=Path, help="write summary + per-row buckets as JSON")
    args = parser.parse_args(argv)
    results, rows = {}, {}
    for spec in args.runs:
        label, _, path = spec.partition("=")
        if not path:
            parser.error(f"expected LABEL=path, got {spec!r}")
        results[label], rows[label] = score_file(Path(path))
    print(markdown_table(results))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"summary": results, "rows": rows}, ensure_ascii=False, indent=2),
                            encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
