"""AI 1차 판정과 기존 원료 매핑을 비교해 잠정 정밀도·재현율을 계산한다."""

import argparse
from collections import Counter
import json
from pathlib import Path


def stratum(row: dict) -> str:
    return row["rule"] if row["status"] == "matched" else row["status"]


def _metrics(counts: dict) -> dict:
    tp, fp, fn = (counts[k] for k in ("tp", "fp", "fn"))
    return {**counts,
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None}


def score(report_rows: list[dict], review_rows: list[dict], manifest: dict) -> dict:
    predictions = {row["ingredient_occurrence_id"]: row for row in report_rows}
    if len(predictions) != len(report_rows):
        raise ValueError("duplicate prediction IDs")
    if not review_rows or len({r["ingredient_occurrence_id"] for r in review_rows}) != len(review_rows):
        raise ValueError("empty or duplicate review IDs")
    sample = Counter(tp=0, fp=0, fn=0, tn=0)
    weighted = Counter(tp=0.0, fp=0.0, fn=0.0, tn=0.0)
    unresolved = Counter()
    resolved = Counter()
    for review in review_rows:
        pi_id = review["ingredient_occurrence_id"]
        if pi_id not in predictions:
            raise ValueError(f"unknown review ID: {pi_id}")
        prediction = predictions[pi_id]
        group = stratum(prediction)
        label = review.get("ai_draft") or {}
        decision = label.get("decision")
        if decision is None:
            raise ValueError(f"unlabeled case: {pi_id}")
        if decision == "UNRESOLVED":
            unresolved[group] += 1
            continue
        if decision not in {"MATCH", "NO_MATCH"}:
            raise ValueError(f"invalid decision: {decision!r}")
        gold_id = label.get("master_id") if decision == "MATCH" else None
        if decision == "MATCH" and not gold_id:
            raise ValueError(f"MATCH without master_id: {pi_id}")
        pred_id = prediction["masters"][0]["ingredient_id"] if prediction["status"] == "matched" else None
        weight = (manifest["population_by_stratum"][group] /
                  manifest["sampled_by_stratum"][group])
        if pred_id and pred_id == gold_id:
            categories = ("tp",)
        elif pred_id and gold_id:
            categories = ("fp", "fn")
        elif pred_id:
            categories = ("fp",)
        elif gold_id:
            categories = ("fn",)
        else:
            categories = ("tn",)
        for category in categories:
            sample[category] += 1
            weighted[category] += weight
        resolved[group] += 1
    return {"basis": "AI draft, not human-verified gold", "population_estimate_valid": False,
            "sample_total": len(review_rows),
            "resolved": sum(resolved.values()), "unresolved": sum(unresolved.values()),
            "resolved_by_stratum": dict(sorted(resolved.items())),
            "unresolved_by_stratum": dict(sorted(unresolved.items())),
            "sample": _metrics(dict(sample)), "stratified_weighted": _metrics(dict(weighted)),
            "weighting_note": "N_h/n_h among AI-resolved cases only. Unresolved cases are not random; weighted rates are not a validated population estimate."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = [json.loads(line) for line in args.report.read_text(encoding="utf-8").splitlines()]
    review = [json.loads(line) for line in args.review.read_text(encoding="utf-8").splitlines()]
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    result = score(report, review, manifest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
