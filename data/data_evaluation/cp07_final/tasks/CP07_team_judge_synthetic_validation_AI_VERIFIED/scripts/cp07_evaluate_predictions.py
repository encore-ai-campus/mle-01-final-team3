#!/usr/bin/env python3
"""Offline CP07 task metrics. Never calls a model or a network service."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def read_jsonl(path: str) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def approved_gold(row: dict) -> bool:
    return (row.get("golden") is True and row.get("approval_status") == "APPROVED"
            and row.get("human_review_status") in {"REVIEWED", "SOURCE_FIDELITY_REVIEWED"})


def set_value(value):
    if value is None:
        return set()
    if isinstance(value, list):
        return {str(x) for x in value}
    return {str(value)}


def edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(cur[-1] + 1, prev[j] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _object_counts(truth: list, prediction: list) -> dict:
    canon = lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    expected = {canon(item) for item in truth}
    guessed = {canon(item) for item in prediction}
    return {"tp": len(expected & guessed), "fp": len(guessed - expected), "fn": len(expected - guessed),
            "exact_set_match": expected == guessed}


def _scores(counts: dict) -> dict:
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision is not None and recall is not None and precision + recall else None
    return {"micro_precision": precision, "micro_recall": recall, "micro_f1": f1,
            "true_positive_objects": tp, "false_positive_objects": fp, "false_negative_objects": fn}


def extraction_metrics(reference: dict, prediction: dict) -> dict:
    """Exact-object entity and relationship metrics for one NER/RE row."""
    ref = reference.get("reference") if isinstance(reference.get("reference"), dict) else reference
    if not isinstance(ref, dict):
        ref = {}
    extraction = ref.get("extraction") if isinstance(ref.get("extraction"), dict) else ref
    spans = extraction.get("entity_spans") or []
    schema = extraction.get("schema_instance") or ref.get("schema_instance") or {}
    relationships = schema.get("relationships") if isinstance(schema, dict) else None
    if relationships is None:
        relationships = extraction.get("relationships") or ref.get("relationships") or []
    predicted_spans = prediction.get("entity_spans") or [] if isinstance(prediction, dict) else []
    predicted_relationships = prediction.get("relationships") or [] if isinstance(prediction, dict) else []
    entity_counts = _object_counts(spans, predicted_spans)
    relation_counts = _object_counts(relationships, predicted_relationships)
    return {"entity_span": _scores(entity_counts), "entity_span_exact_set_match": entity_counts["exact_set_match"],
            "relationship": _scores(relation_counts), "relationship_exact_set_match": relation_counts["exact_set_match"],
            "relationship_reference_present": isinstance(schema, dict) and "relationships" in schema}


def ocr_reference_text(row: dict) -> str:
    """Return the human-confirmed transcription, never the review outcome."""
    for key in ("reference_transcription", "label"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value
    raise ValueError("OCR reference row has no human-confirmed transcription")


def ocr_reference_key(rows: list[dict], requested: str | None = None) -> str:
    """Choose a unique OCR row key; case_id can identify multiple image regions."""
    candidates = [requested] if requested else ["task_id", "id", "case_id"]
    for key in candidates:
        if not key:
            continue
        values = [str(row.get(key)) for row in rows]
        if rows and all(row.get(key) is not None for row in rows) and len(set(values)) == len(values):
            return key
    if not rows:
        return requested or "task_id"
    raise ValueError("OCR reference rows have no unique requested ID field")


def main() -> None:
    p = argparse.ArgumentParser(description="CP07 offline evaluator; no API/network calls")
    p.add_argument("--task", choices=["judge", "search", "react", "extraction", "ocr"], required=True)
    p.add_argument("--reference-file", required=True, help="Included task JSONL")
    p.add_argument("--prediction-file", required=True, help="JSONL with id (or case_id) and prediction")
    p.add_argument("--mode", choices=["gold", "approved-baseline", "proxy", "ocr-source"], required=True)
    p.add_argument("--id-field", help="Optional join key; OCR defaults to a unique task_id, id, or case_id")
    p.add_argument("--k", type=int, default=10)
    a = p.parse_args()
    refs = read_jsonl(a.reference_file)
    preds = read_jsonl(a.prediction_file)
    ref_key = ocr_reference_key(refs, a.id_field) if a.task == "ocr" else (a.id_field or "id")
    if any(r.get(ref_key) is None for r in refs):
        raise ValueError(f"reference rows missing join key: {ref_key}")
    if any(r.get(ref_key) is None for r in preds):
        raise ValueError(f"prediction rows missing join key: {ref_key}")
    rmap = {str(r[ref_key]): r for r in refs if r.get(ref_key) is not None}
    pmap = {str(r[ref_key]): r.get("prediction") for r in preds if r.get(ref_key) is not None}
    if len(rmap) != len(refs):
        raise ValueError(f"duplicate reference join key: {ref_key}")
    if len(pmap) != len(preds):
        raise ValueError(f"duplicate prediction join key: {ref_key}")
    pairs = [(rmap[k], pmap[k]) for k in rmap.keys() & pmap.keys()]
    if a.mode == "gold":
        pairs = [(r, q) for r, q in pairs if approved_gold(r)]
    elif a.mode == "approved-baseline":
        pairs = [(r, q) for r, q in pairs if r.get("reviewStatus") == "APPROVED" and r.get("split") in {"train", "validation"}]
    elif a.mode == "proxy":
        pairs = [(r, q) for r, q in pairs if r.get("approval_status") == "NOT_APPROVED" or r.get("golden") is False]
    elif a.mode == "ocr-source":
        pairs = [(r, q) for r, q in pairs if r.get("human_review_status") == "SOURCE_FIDELITY_REVIEWED"]

    result = {"task": a.task, "mode": a.mode, "reference_rows": len(refs), "prediction_rows": len(preds),
              "matched_rows": len(pairs), "coverage": len(pairs) / len(refs) if refs else None,
              "external_calls": 0, "metric_status": "NO_SCORABLE_ROWS" if not pairs else "SCORABLE"}
    if a.task == "judge":
        truth, guess = [], []
        code_ok = []
        for r, q in pairs:
            if "decision" in r:
                y = r.get("decision")
                codes = ([r["violationCode"]] if r.get("violationCode") else []) + list(r.get("additionalViolationCodes") or [])
            else:
                y, codes = r.get("candidate_decision"), r.get("candidate_codes")
            if not isinstance(q, dict):
                continue
            pred, pred_codes = q.get("decision"), q.get("violation_codes", q.get("violationCode"))
            if y is None or pred is None:
                continue
            truth.append(str(y)); guess.append(str(pred))
            if y == "UNSUITABLE":
                code_ok.append(set_value(codes) == set_value(pred_codes))
        pos = "UNSUITABLE"
        tp = sum(y == pos and z == pos for y, z in zip(truth, guess))
        fp = sum(y != pos and z == pos for y, z in zip(truth, guess))
        fn = sum(y == pos and z != pos for y, z in zip(truth, guess))
        tn = sum(y != pos and z != pos for y, z in zip(truth, guess))
        result["metrics"] = {"decision_accuracy": sum(y == z for y, z in zip(truth, guess)) / len(truth) if truth else None,
                             "unsuitable_false_positive_rate": fp / (fp + tn) if fp + tn else None,
                             "unsuitable_false_negative_rate": fn / (fn + tp) if fn + tp else None,
                             "subcode_exact_set_accuracy_on_unsuitable": sum(code_ok) / len(code_ok) if code_ok else None,
                             "subcode_scorable_rows": len(code_ok)}
    elif a.task == "search":
        hits = []
        for r, q in pairs:
            target = r.get("reference", {}).get("required_evidence_ids", [])
            ranked = q if isinstance(q, list) else (q or {}).get("evidence_ids", [])
            relevant = set_value(target)
            hits.append(bool(relevant & set_value((ranked or [])[:a.k])))
        result["metrics"] = {f"Hit@{a.k}": sum(hits) / len(hits) if hits else None}
    elif a.task == "react":
        recovered = []; unnecessary = []
        for r, q in pairs:
            ref = r.get("reference", {})
            expected_more = ref.get("more_search_candidate")
            pred = q or {}
            searched = bool(pred.get("searched_more"))
            new_ids = set_value(pred.get("new_evidence_ids"))
            if expected_more is True:
                recovered.append(searched and bool(new_ids & set_value(ref.get("supplementary_observation_evidence_ids"))))
            elif expected_more is False:
                unnecessary.append(searched)
        result["metrics"] = {"recovery_rate_when_more_search_expected": sum(recovered) / len(recovered) if recovered else None,
                             "unnecessary_search_rate_when_not_expected": sum(unnecessary) / len(unnecessary) if unnecessary else None,
                             "recovery_scorable_rows": len(recovered), "unnecessary_search_scorable_rows": len(unnecessary)}
    elif a.task == "extraction":
        entity_counts = {"tp": 0, "fp": 0, "fn": 0}
        relation_counts = {"tp": 0, "fp": 0, "fn": 0}
        entity_exact = []
        relation_exact = []
        relation_rows = 0
        for r, q in pairs:
            row_metrics = extraction_metrics(r, q if isinstance(q, dict) else {})
            for key, value in row_metrics["entity_span"].items():
                if key in entity_counts:
                    entity_counts[key] += value
            entity_exact.append(row_metrics["entity_span_exact_set_match"])
            if row_metrics["relationship_reference_present"]:
                relation_rows += 1
                for key, value in row_metrics["relationship"].items():
                    if key in relation_counts:
                        relation_counts[key] += value
                relation_exact.append(row_metrics["relationship_exact_set_match"])
        entity_score = _scores(entity_counts)
        relation_score = _scores(relation_counts)
        result["metrics"] = {
            "entity_span_micro_precision": entity_score["micro_precision"],
            "entity_span_micro_recall": entity_score["micro_recall"],
            "entity_span_micro_f1": entity_score["micro_f1"],
            "entity_span_exact_set_accuracy": sum(entity_exact) / len(entity_exact) if entity_exact else None,
            "relationship_micro_precision": relation_score["micro_precision"],
            "relationship_micro_recall": relation_score["micro_recall"],
            "relationship_micro_f1": relation_score["micro_f1"],
            "relationship_exact_set_accuracy": sum(relation_exact) / len(relation_exact) if relation_exact else None,
            "relationship_scorable_rows": relation_rows,
            "scope": "exact entity span and relationship objects; AI references report proxy agreement only",
        }
    else:
        cers = []
        for r, q in pairs:
            pred = q.get("text", "") if isinstance(q, dict) else q
            truth = ocr_reference_text(r); pred = str(pred or "")
            cers.append(edit_distance(truth, pred) / max(1, len(truth)))
        result["metrics"] = {"mean_character_error_rate": sum(cers) / len(cers) if cers else None,
                             "scope": "OCR source transcription only; not legal/advertising correctness"}
    result["interpretation"] = {
        "gold": "Final evaluation only for explicit approved GOLD rows.",
        "approved-baseline": "Legacy approved Train/Validation development benchmark; not final fixed-Test GOLD.",
        "proxy": "Diagnostic agreement with AI_VERIFIED references only; not accuracy or authorization.",
        "ocr-source": "Existing human OCR transcription agreement only; legal judgment is out of scope.",
    }[a.mode]
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
