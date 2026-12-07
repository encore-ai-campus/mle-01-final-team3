"""Pure post-hoc CP08 scoring metrics. Gold fields must stay outside prompts."""
from __future__ import annotations

from collections import Counter
import math
import statistics


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(p * len(ordered)) - 1)], 4)


def _f1(tp: int, fp: int, fn: int, support: int) -> float | None:
    value = _f1_value(tp, fp, fn, support)
    return round(value, 4) if value is not None else None


def _f1_value(tp: int, fp: int, fn: int, support: int) -> float | None:
    if support == 0:
        return None
    return 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0


def aggregate_judge_metrics(cases: list[dict], *, input_cost_per_million: float | None = None,
                            output_cost_per_million: float | None = None) -> dict:
    """Score every supplied case; rejected, NO_EVIDENCE, and failed rows remain errors."""
    n = len(cases)
    positive = [row for row in cases if row.get("gold", {}).get("decision") == "UNSUITABLE"]
    negative = [row for row in cases if row.get("gold", {}).get("decision") == "SUITABLE"]
    def valid_prediction(row: dict) -> bool:
        return bool(row.get("valid", row.get("prediction") is not None)) and row.get("prediction") is not None

    tp = sum(valid_prediction(row) and row["prediction"].get("decision") == "UNSUITABLE"
             and row.get("gold", {}).get("decision") == "UNSUITABLE" for row in cases)
    fp = sum(valid_prediction(row) and row["prediction"].get("decision") == "UNSUITABLE"
             and row.get("gold", {}).get("decision") == "SUITABLE" for row in cases)
    unsuitable_as_suitable = sum(valid_prediction(row) and row["prediction"].get("decision") == "SUITABLE"
                                  and row.get("gold", {}).get("decision") == "UNSUITABLE" for row in cases)
    fn = len(positive) - tp
    tn = sum(valid_prediction(row) and row["prediction"].get("decision") == "SUITABLE"
             and row.get("gold", {}).get("decision") == "SUITABLE" for row in cases)
    invalid_suitable = sum(not valid_prediction(row) and row.get("gold", {}).get("decision") == "SUITABLE"
                           for row in cases)
    invalid_unsuitable = sum(not valid_prediction(row) and row.get("gold", {}).get("decision") == "UNSUITABLE"
                             for row in cases)
    suitable_fn = fp + invalid_suitable
    f1_unsuitable_raw = _f1_value(tp, fp, fn, len(positive))
    f1_suitable_raw = _f1_value(tn, unsuitable_as_suitable, suitable_fn, len(negative))
    f1_unsuitable = round(f1_unsuitable_raw, 4) if f1_unsuitable_raw is not None else None
    f1_suitable = round(f1_suitable_raw, 4) if f1_suitable_raw is not None else None
    macro_values = [value for value in (f1_unsuitable_raw, f1_suitable_raw) if value is not None]
    valid_count = sum(bool(row.get("valid", row.get("prediction") is not None)) for row in cases)
    code_correct = sum(row.get("gold", {}).get("decision") == "UNSUITABLE"
                       and row.get("prediction") is not None
                       and row["prediction"].get("decision") == "UNSUITABLE"
                       and row["prediction"].get("violationCode") == row.get("gold", {}).get("violationCode")
                       for row in cases)
    evidence_cases = [row for row in positive if row.get("gold", {}).get("evidenceIds")]
    durations = [float(row["seconds"]) for row in cases if row.get("seconds") is not None]
    input_tokens = sum(int(row.get("inputTokens") or 0) for row in cases)
    output_tokens = sum(int(row.get("outputTokens") or 0) for row in cases)
    no_evidence = sum(str(row.get("searchStatus", "")).upper() in {"EMPTY", "NO_EVIDENCE"}
                      or row.get("failureType") == "NO_EVIDENCE" for row in cases)
    search_failed = sum(str(row.get("searchStatus", "")).upper() == "FAILED"
                        or row.get("failureType") == "SEARCH_FAILED" for row in cases)
    model_failed = sum(row.get("rejected") in {"http_error", "timeout", "model_error"}
                       or row.get("failureType") == "MODEL_FAILED" for row in cases)
    rejections = Counter(row["rejected"] for row in cases if row.get("rejected"))
    model_calls = sum(int(row.get("modelCalls", 1)) for row in cases)
    search_calls = sum(int(row.get("searchCalls", 0)) for row in cases)
    cost = None
    if input_cost_per_million is not None and output_cost_per_million is not None:
        cost = round(input_tokens * input_cost_per_million / 1_000_000
                     + output_tokens * output_cost_per_million / 1_000_000, 8)
    partial_evidence_matches = 0
    exact_evidence_matches = 0
    citable_rows = 0
    predicted_citations = 0
    supported_citations = 0
    for row in evidence_cases:
        predicted = set((row.get("prediction") or {}).get("evidenceIds") or [])
        gold_ids = set(row.get("gold", {}).get("evidenceIds") or [])
        partial_evidence_matches += bool(predicted & gold_ids)
        exact_evidence_matches += predicted == gold_ids
        citable = set(row.get("citableEvidenceIds") or [])
        code_map = row.get("citableEvidenceCodes") or {}
        predicted_citations += len(predicted)
        valid_citable = {
            evidence_id for evidence_id in predicted & citable
            if row.get("prediction", {}).get("decision") == "UNSUITABLE"
            and row.get("prediction", {}).get("violationCode") in code_map.get(evidence_id, [])
        }
        supported_citations += len(valid_citable)
        citable_rows += bool(valid_citable)
    retrieval_count = sum(bool(row.get("goldEvidenceRetrieved")) for row in evidence_cases)
    gpu_values = [int(row["gpuMemoryPeakMiB"]) for row in cases if row.get("gpuMemoryPeakMiB") is not None]
    return {
        "samples": n,
        "positiveSamples": len(positive),
        "negativeSamples": len(negative),
        "truePositive": tp,
        "falsePositive": fp,
        "falseNegative": fn,
        "trueNegative": tn,
        "accuracy": _rate(tp + tn, n),
        "precision": _rate(tp, tp + fp),
        "recall": _rate(tp, tp + fn),
        "f1": _f1(tp, fp, fn, len(positive)),
        "macroF1": round(sum(macro_values) / len(macro_values), 4) if macro_values else None,
        "unsuitableFalseNegativeRate": _rate(fn, len(positive)),
        "suitableFalsePositiveRate": _rate(fp, len(negative)),
        "suitableFalseNegativeRate": _rate(suitable_fn, len(negative)),
        "representativeCodeAccuracy": _rate(code_correct, len(positive)),
        "goldEvidenceRetrievalRate": _rate(retrieval_count, len(evidence_cases)),
        "goldEvidencePartialMatchRate": _rate(partial_evidence_matches, len(evidence_cases)),
        "goldEvidenceExactMatchRate": _rate(exact_evidence_matches, len(evidence_cases)),
        # Backwards-compatible name now means a supported citation, not mere ID overlap.
        "goldEvidenceCitationRate": _rate(citable_rows, len(evidence_cases)),
        "citableEvidenceCitationRate": _rate(citable_rows, len(evidence_cases)),
        "citableEvidenceCitationPrecision": _rate(supported_citations, predicted_citations),
        "unsupportedCitationCount": predicted_citations - supported_citations,
        "validOutputs": valid_count,
        "invalidSuitableRows": invalid_suitable,
        "invalidUnsuitableRows": invalid_unsuitable,
        "invalidOutputs": n - valid_count,
        "invalidOutputRate": _rate(n - valid_count, n),
        "validOutputRate": _rate(valid_count, n),
        "noEvidenceRows": no_evidence,
        "noEvidenceRate": _rate(no_evidence, n),
        "searchFailureRows": search_failed,
        "searchFailureRate": _rate(search_failed, n),
        "modelFailureRows": model_failed,
        "rejections": dict(sorted(rejections.items())),
        "inputTokens": input_tokens,
        "outputTokens": output_tokens,
        "modelCalls": model_calls,
        "searchCalls": search_calls,
        "latencyMeanSeconds": round(statistics.fmean(durations), 4) if durations else None,
        "latencyP50Seconds": _percentile(durations, 0.50),
        "latencyP95Seconds": _percentile(durations, 0.95),
        "estimatedInferenceCost": cost,
        "gpuMemoryPeakMiB": max(gpu_values) if gpu_values else None,
    }


def case_groups(rows: list[dict]) -> dict[str, list[int]]:
    """Return zero-based post-hoc group indexes; never used to construct a prompt."""
    groups = {
        "approved_validation": [], "ai_verified_validation": [],
        "original_product_facts_present": [], "original_product_facts_absent": [],
        "original_product_conditions_present": [], "original_product_conditions_absent": [],
        "original_product_context_present": [], "original_product_context_absent": [],
        "initial_gold_all_true": [], "initial_gold_all_false": [],
        "no_gold_evidence_specified": [], "r3b_triggered": [], "r3b_not_triggered": [],
        "supplementary_gold_recovered": [],
    }
    for index, row in enumerate(rows):
        if row.get("cp07Set") == "approved_baseline":
            groups["approved_validation"].append(index)
        elif row.get("cp07Set") == "ai_verified":
            groups["ai_verified_validation"].append(index)
        if row.get("originalProductFactsCount", 0) > 0:
            groups["original_product_facts_present"].append(index)
        else:
            groups["original_product_facts_absent"].append(index)
        if row.get("originalProductConditionsPresent") is True:
            groups["original_product_conditions_present"].append(index)
        else:
            groups["original_product_conditions_absent"].append(index)
        if row.get("originalProductContextPresent") is True:
            groups["original_product_context_present"].append(index)
        else:
            groups["original_product_context_absent"].append(index)
        if row.get("goldAllInitial") is True:
            groups["initial_gold_all_true"].append(index)
        elif row.get("goldAllInitial") is False:
            groups["initial_gold_all_false"].append(index)
        if not row.get("goldEvidenceIds"):
            groups["no_gold_evidence_specified"].append(index)
        if row.get("r3bTriggered") is True:
            groups["r3b_triggered"].append(index)
        elif row.get("r3bTriggered") is False:
            groups["r3b_not_triggered"].append(index)
        if row.get("supplementaryGoldRecovered") is True:
            groups["supplementary_gold_recovered"].append(index)
    return groups
