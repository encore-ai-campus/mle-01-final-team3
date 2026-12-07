from scripts.cp08_metrics import aggregate_judge_metrics, case_groups


def test_metrics_keep_rejected_and_failed_rows_in_all_denominators():
    cases = [
        {"gold": {"decision": "UNSUITABLE", "violationCode": "1-가", "evidenceIds": ["law:x"]},
         "prediction": {"decision": "UNSUITABLE", "violationCode": "1-가", "evidenceIds": ["law:x"]},
         "valid": True, "seconds": 1.0, "inputTokens": 100, "outputTokens": 20},
        {"gold": {"decision": "SUITABLE", "violationCode": None, "evidenceIds": []},
         "prediction": None, "valid": False, "rejected": "schema", "seconds": 3.0,
         "inputTokens": 110, "outputTokens": 0},
        {"gold": {"decision": "UNSUITABLE", "violationCode": "5-나", "evidenceIds": ["law:y"]},
         "prediction": None, "valid": False, "rejected": "http_error", "searchStatus": "FAILED",
         "seconds": 5.0, "inputTokens": 120, "outputTokens": 0},
    ]

    metrics = aggregate_judge_metrics(cases, input_cost_per_million=1.0, output_cost_per_million=2.0)

    assert metrics["samples"] == 3
    assert metrics["accuracy"] == round(1 / 3, 4)
    assert metrics["precision"] == 1.0
    assert metrics["recall"] == 0.5
    assert metrics["f1"] == round(2 / 3, 4)
    assert metrics["macroF1"] == round((0.0 + 2 / 3) / 2, 4)
    assert metrics["invalidOutputRate"] == round(2 / 3, 4)
    assert metrics["searchFailureRows"] == 1
    assert metrics["noEvidenceRows"] == 0
    assert metrics["inputTokens"] == 330 and metrics["outputTokens"] == 20
    assert metrics["modelCalls"] == 3
    assert metrics["latencyMeanSeconds"] == 3.0
    assert metrics["estimatedInferenceCost"] == round((330 + 40) / 1_000_000, 8)


def test_case_groups_use_labels_only_for_posthoc_grouping():
    rows = [
        {"cp07Set": "approved_baseline", "goldAllInitial": True, "goldEvidenceIds": ["x"],
         "r3bTriggered": True, "supplementaryGoldRecovered": True},
        {"cp07Set": "ai_verified", "goldAllInitial": False, "goldEvidenceIds": [],
         "r3bTriggered": False, "supplementaryGoldRecovered": False},
    ]

    groups = case_groups(rows)

    assert groups["approved_validation"] == [0]
    assert groups["ai_verified_validation"] == [1]
    assert groups["initial_gold_all_true"] == [0]
    assert groups["initial_gold_all_false"] == [1]
    assert groups["no_gold_evidence_specified"] == [1]
    assert groups["r3b_triggered"] == [0]
    assert groups["r3b_not_triggered"] == [1]
    assert groups["supplementary_gold_recovered"] == [0]


def test_invalid_suitable_response_counts_as_suitable_false_negative_for_macro_f1():
    cases = [
        {"gold": {"decision": "UNSUITABLE", "violationCode": "1-가", "evidenceIds": ["law:u"]},
         "prediction": {"decision": "UNSUITABLE", "violationCode": "1-가", "evidenceIds": ["law:u"]},
         "valid": True},
        {"gold": {"decision": "SUITABLE", "violationCode": None, "evidenceIds": []},
         "prediction": {"decision": "SUITABLE", "violationCode": None, "evidenceIds": []}, "valid": True},
        {"gold": {"decision": "SUITABLE", "violationCode": None, "evidenceIds": []},
         "prediction": None, "valid": False, "rejected": "timeout"},
    ]

    metrics = aggregate_judge_metrics(cases)

    assert metrics["accuracy"] == round(2 / 3, 4)
    assert metrics["macroF1"] == round((1 + 2 / 3) / 2, 4)
    assert metrics["suitableFalsePositiveRate"] == 0.0
    assert metrics["invalidSuitableRows"] == 1
    assert metrics["invalidUnsuitableRows"] == 0


def test_evidence_metrics_separate_partial_exact_and_citable_citations():
    cases = [{
        "gold": {"decision": "UNSUITABLE", "violationCode": "1-가", "evidenceIds": ["law:a", "law:b"]},
        "prediction": {"decision": "UNSUITABLE", "violationCode": "1-가", "evidenceIds": ["law:a", "law:outside"]},
        "valid": True,
        "goldEvidenceRetrieved": True,
        "citableEvidenceIds": ["law:a"],
        "citableEvidenceCodes": {"law:a": ["1-가"]},
    }, {
        "gold": {"decision": "UNSUITABLE", "violationCode": "2-가", "evidenceIds": ["law:c"]},
        "prediction": None,
        "valid": False,
        "goldEvidenceRetrieved": False,
        "citableEvidenceIds": ["law:c"],
        "citableEvidenceCodes": {"law:c": ["2-가"]},
    }]

    metrics = aggregate_judge_metrics(cases)

    assert metrics["goldEvidencePartialMatchRate"] == 0.5
    assert metrics["goldEvidenceExactMatchRate"] == 0.0
    assert metrics["citableEvidenceCitationRate"] == 0.5
    assert metrics["goldEvidenceCitationRate"] == metrics["citableEvidenceCitationRate"]
    assert metrics["citableEvidenceCitationPrecision"] == 0.5
    assert metrics["unsupportedCitationCount"] == 1
