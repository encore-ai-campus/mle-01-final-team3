import json

from scripts import evaluate_cp08_conditions
from scripts.evaluate_cp08_conditions import CONDITION_FILES, parse_gpu_memory_mib, run_conditions
from src.supervisor.fixed_review import response_schema


def test_gpu_memory_sampler_parser_uses_peak_for_multiple_gpus():
    assert parse_gpu_memory_mib("1200\n  2400\n") == 2400
    assert parse_gpu_memory_mib("N/A\n") is None


def _jsonl(rows):
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def _row(decision="SUITABLE", evidence_id=None, product_facts=None, context=""):
    payload = {"sentenceId": "s1", "text": "claim", "productCategory": "GENERAL_FOOD",
               "productFacts": product_facts or [], "context": context, "evidence": []}
    if evidence_id:
        payload["evidence"].append({"id": evidence_id, "kind": "LAW", "reference": "Article 1", "allowedCodes": ["1-가"]})
    target = {"sentenceId": "s1", "decision": decision, "violationCode": "1-가" if decision == "UNSUITABLE" else None,
              "rationale": "posthoc target", "evidenceIds": [evidence_id] if evidence_id else [], "caseIds": []}
    return {"prompt": [{"role": "system", "content": "system"},
                        {"role": "user", "content": json.dumps(payload)}],
            "completion": [{"role": "assistant", "content": json.dumps(target)}]}


def test_mock_runner_executes_all_four_conditions_with_one_model_and_logs_inputs(tmp_path):
    datasets = tmp_path / "datasets"
    datasets.mkdir()
    rows = [_row("UNSUITABLE", "law:gold"),
            _row("SUITABLE", context=json.dumps({"productFacts": [{"fact": "original"}],
                                                "productConditions": {"product_spec": "source condition"}}))]
    for filename in CONDITION_FILES.values():
        (datasets / filename).write_text(_jsonl(rows), encoding="utf-8")
    case_manifest = [{"id": "M1", "modelCallExpectedA": True, "modelCallExpectedC": True, "R3bTriggered": True,
                      "initialSearchStatus": "FOUND", "annexItemSearchCalls": 1,
                      "reactController": {"action": "annex_item_search", "calls": 1, "trace": "separate trace"}},
                     {"id": "M2", "modelCallExpectedA": True, "modelCallExpectedC": True, "R3bTriggered": False,
                      "initialSearchStatus": "FOUND", "annexItemSearchCalls": 0,
                      "reactController": {"action": "none", "calls": 0, "trace": "no search"}}]
    (datasets / "per_case_experiment_manifest.jsonl").write_text(_jsonl(case_manifest), encoding="utf-8")
    inputs = [{"id": "M1", "cp07Set": "approved_baseline"}, {"id": "M2", "cp07Set": "ai_verified"}]
    targets = [{"id": "M1", "evidenceIds": ["law:gold"]}, {"id": "M2", "evidenceIds": []}]
    labels = tmp_path / "labels"
    labels.mkdir()
    (labels / "validation_inputs.jsonl").write_text(_jsonl(inputs), encoding="utf-8")
    (labels / "validation_targets.jsonl").write_text(_jsonl(targets), encoding="utf-8")
    sent = []

    def mock_send(body):
        sent.append(body)
        return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
            "sentenceId": "s1", "decision": "SUITABLE", "violationCode": None,
            "rationale": "mock response", "evidenceIds": [], "caseIds": []})}}]}

    manifest = run_conditions(datasets, labels, tmp_path / "out", model="mock-same-model",
                              schema=response_schema(), send=mock_send, expected_rows=2, run_kind="MOCK_HARNESS_ONLY")

    assert len(sent) == 8
    assert manifest["model"] == "mock-same-model"
    assert manifest["conditions"] == ["A", "B", "C", "D"]
    for condition in "ABCD":
        result = json.loads((tmp_path / "out" / condition / "metrics.json").read_text(encoding="utf-8"))
        assert result["runKind"] == "MOCK_HARNESS_ONLY"
        assert result["notForModelComparison"] is True
        assert result["harness"]["rowsExercised"] == 2
        assert result["harness"]["requestsSent"] == 2
        assert result["harness"]["performanceMetricsWritten"] is False
        assert "scored_predictions.jsonl" not in [p.name for p in (tmp_path / "out" / condition).iterdir()]
        logs = [json.loads(x) for x in (tmp_path / "out" / condition / "model_io.jsonl").read_text(encoding="utf-8").splitlines()]
        assert len(logs) == 2 and logs[0]["model"] == "mock-same-model"
        assert "completion" not in json.dumps(logs)
        if condition in {"C", "D"}:
            traces = [json.loads(x) for x in (tmp_path / "out" / condition / "execution_trace.jsonl").read_text(encoding="utf-8").splitlines()]
            assert traces[0]["reactController"]["trace"] == "separate trace"
            assert "separate trace" not in json.dumps(logs)
    result_a = json.loads((tmp_path / "out" / "A" / "metrics.json").read_text(encoding="utf-8"))
    assert result_a["groupSizes"]["original_product_facts_present"] == 1
    assert result_a["groupSizes"]["original_product_facts_absent"] == 1
    assert result_a["groupSizes"]["original_product_conditions_present"] == 1
    assert result_a["groupSizes"]["original_product_context_present"] == 1


def test_search_failure_and_no_evidence_rows_are_kept_in_denominator(tmp_path):
    datasets = tmp_path / "datasets"
    datasets.mkdir()
    rows = [_row(), _row()]
    for filename in CONDITION_FILES.values():
        (datasets / filename).write_text(_jsonl(rows), encoding="utf-8")
    meta = [{"id": "M1", "modelCallExpectedA": False, "modelCallExpectedC": False, "R3bTriggered": False,
             "initialSearchStatus": "FAILED", "productionSkipReasonA": "search_failed", "productionSkipReasonC": "search_failed"},
            {"id": "M2", "modelCallExpectedA": False, "modelCallExpectedC": False, "R3bTriggered": False,
             "initialSearchStatus": "EMPTY", "productionSkipReasonA": "no_evidence", "productionSkipReasonC": "no_evidence"}]
    (datasets / "per_case_experiment_manifest.jsonl").write_text(_jsonl(meta), encoding="utf-8")
    labels = tmp_path / "labels"
    labels.mkdir()
    (labels / "validation_inputs.jsonl").write_text(_jsonl([{"id": "M1", "cp07Set": "approved_baseline"},
                                                             {"id": "M2", "cp07Set": "ai_verified"}]), encoding="utf-8")
    (labels / "validation_targets.jsonl").write_text(_jsonl([{"id": "M1", "evidenceIds": []},
                                                              {"id": "M2", "evidenceIds": []}]), encoding="utf-8")
    calls = []

    def forbidden_send(_):
        calls.append(True)
        raise AssertionError("production skips must not be sent to the model")

    run_conditions(datasets, labels, tmp_path / "out", model="mock", schema=response_schema(), send=forbidden_send,
                   expected_rows=2, run_kind="MOCK_HARNESS_ONLY")

    metrics = json.loads((tmp_path / "out" / "A" / "metrics.json").read_text(encoding="utf-8"))["harness"]
    assert calls == []
    assert metrics["rowsExercised"] == 2
    assert metrics["requestsSent"] == 0
    assert metrics["schemaAcceptedResponses"] == 0


def test_all_model_request_failures_are_marked_non_comparable(tmp_path):
    datasets = tmp_path / "datasets"
    datasets.mkdir()
    rows = [_row("UNSUITABLE", "law:gold"), _row()]
    for filename in CONDITION_FILES.values():
        (datasets / filename).write_text(_jsonl(rows), encoding="utf-8")
    (datasets / "per_case_experiment_manifest.jsonl").write_text(_jsonl([
        {"id": "M1", "modelCallExpectedA": True, "modelCallExpectedC": True, "R3bTriggered": False,
         "initialSearchStatus": "FOUND"},
        {"id": "M2", "modelCallExpectedA": True, "modelCallExpectedC": True, "R3bTriggered": False,
         "initialSearchStatus": "FOUND"},
    ]), encoding="utf-8")
    labels = tmp_path / "labels"
    labels.mkdir()
    (labels / "validation_inputs.jsonl").write_text(_jsonl([
        {"id": "M1", "cp07Set": "approved_baseline"}, {"id": "M2", "cp07Set": "ai_verified"},
    ]), encoding="utf-8")
    (labels / "validation_targets.jsonl").write_text(_jsonl([
        {"id": "M1", "evidenceIds": ["law:gold"]}, {"id": "M2", "evidenceIds": []},
    ]), encoding="utf-8")

    def unavailable(_body):
        raise ConnectionError("vLLM is unavailable")

    manifest = run_conditions(datasets, labels, tmp_path / "out", model="fine-tuned", schema=response_schema(),
                              send=unavailable, expected_rows=2)

    assert manifest["overallStatus"] == "FAILED"
    assert manifest["conditionStatuses"] == {condition: "FAILED_ALL_MODEL_REQUESTS" for condition in "ABCD"}
    for condition in "ABCD":
        result = json.loads((tmp_path / "out" / condition / "metrics.json").read_text(encoding="utf-8"))
        assert result["notForModelComparison"] is True
        assert result["failureSummary"]["modelRequests"] == 2
        assert result["failureSummary"]["modelFailures"] == 2
        assert "metrics" not in result


def test_cli_checks_server_before_creating_any_evaluation_output(tmp_path, monkeypatch, capsys):
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps(response_schema()), encoding="utf-8")
    out_dir = tmp_path / "results" / "run"

    def server_unavailable(*_args, **_kwargs):
        raise ValueError("selected alias is unavailable")

    monkeypatch.setattr(evaluate_cp08_conditions.engine, "require_served_model", server_unavailable)
    exit_code = evaluate_cp08_conditions.main([
        "--dataset-dir", str(tmp_path / "datasets"), "--labels-dir", str(tmp_path / "labels"),
        "--out-dir", str(out_dir), "--model", "selected-alias", "--schema", str(schema),
    ])

    assert exit_code == 1
    assert not out_dir.exists()
    assert "selected alias is unavailable" in capsys.readouterr().err


def _condition_input_tree(tmp_path, rows):
    datasets = tmp_path / "datasets"
    datasets.mkdir()
    for filename in CONDITION_FILES.values():
        (datasets / filename).write_text(_jsonl(rows), encoding="utf-8")
    ids = [f"M{index + 1}" for index in range(len(rows))]
    (datasets / "per_case_experiment_manifest.jsonl").write_text(_jsonl([
        {"id": row_id, "modelCallExpectedA": True, "modelCallExpectedC": True,
         "initialSearchStatus": "FOUND", "R3bTriggered": False}
        for row_id in ids]), encoding="utf-8")
    labels = tmp_path / "labels"
    labels.mkdir()
    (labels / "validation_inputs.jsonl").write_text(_jsonl([
        {"id": row_id, "cp07Set": "approved_baseline" if index == 0 else "ai_verified"}
        for index, row_id in enumerate(ids)]), encoding="utf-8")
    (labels / "validation_targets.jsonl").write_text(_jsonl([
        {"id": row_id, "evidenceIds": []} for row_id in ids]), encoding="utf-8")
    return datasets, labels


def _valid_response(decision="SUITABLE"):
    return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
        "sentenceId": "s1", "decision": decision,
        "violationCode": "1-가" if decision == "UNSUITABLE" else None,
        "rationale": "valid", "evidenceIds": [], "caseIds": []})}}]}


def test_zero_valid_json_responses_fail_closed_but_preserve_raw_diagnostics(tmp_path):
    datasets, labels = _condition_input_tree(tmp_path, [_row(), _row()])
    report = run_conditions(datasets, labels, tmp_path / "out", model="model", schema=response_schema(),
                            send=lambda _body: {"choices": [{"message": {"content": "not-json"}}]},
                            conditions=("A",), expected_rows=2)
    metrics = json.loads((tmp_path / "out/A/metrics.json").read_text(encoding="utf-8"))
    io_rows = [json.loads(line) for line in (tmp_path / "out/A/model_io.jsonl").read_text(encoding="utf-8").splitlines()]
    assert metrics["evaluationStatus"] == "FAILED_NO_VALID_RESPONSES"
    assert metrics["notForModelComparison"] is True
    assert metrics["failureSummary"]["modelRequests"] == 2
    assert metrics["failureSummary"]["validResponses"] == 0
    assert all(row["response"] == "not-json" for row in io_rows)
    assert report["overallStatus"] == "FAILED"


def test_zero_valid_schema_responses_fail_closed_and_zero_accuracy_is_still_evaluated(tmp_path):
    datasets, labels = _condition_input_tree(tmp_path, [_row(), _row()])
    report = run_conditions(datasets, labels, tmp_path / "out", model="model", schema=response_schema(),
                            send=lambda _body: {"choices": [{"finish_reason": "stop", "message": {
                                "content": json.dumps({"unexpected": True})}}]},
                            conditions=("A",), expected_rows=2)
    metrics = json.loads((tmp_path / "out/A/metrics.json").read_text(encoding="utf-8"))
    assert metrics["evaluationStatus"] == "FAILED_NO_VALID_RESPONSES"
    assert metrics["failureSummary"]["failureTypes"] == {"schema": 2}

    # Valid schema outputs that are wrong remain a normal evaluation, even at 0% accuracy.
    wrong_root = tmp_path / "wrong"
    wrong_root.mkdir()
    datasets2, labels2 = _condition_input_tree(wrong_root, [_row("UNSUITABLE", "law:gold")])
    report2 = run_conditions(datasets2, labels2, tmp_path / "wrong-out", model="model", schema=response_schema(),
                             send=lambda _body: _valid_response("SUITABLE"), conditions=("A",), expected_rows=1)
    metrics2 = json.loads((tmp_path / "wrong-out/A/metrics.json").read_text(encoding="utf-8"))
    assert report2["overallStatus"] == "COMPLETED"
    assert metrics2["evaluationStatus"] == "EVALUATED"
    assert metrics2["metrics"]["recall"] == 0


def test_mixed_valid_and_invalid_responses_remain_in_the_original_denominator(tmp_path):
    datasets, labels = _condition_input_tree(tmp_path, [_row("UNSUITABLE", "law:gold"), _row()])
    calls = iter([_valid_response("SUITABLE"), {"error": "HTTP 503", "rejected": "http_error"}])
    run_conditions(datasets, labels, tmp_path / "out", model="model", schema=response_schema(),
                   send=lambda _body: next(calls), conditions=("A",), expected_rows=2)
    metrics = json.loads((tmp_path / "out/A/metrics.json").read_text(encoding="utf-8"))
    assert metrics["evaluationStatus"] == "EVALUATED"
    assert metrics["metrics"]["samples"] == 2
    assert metrics["metrics"]["invalidOutputs"] == 1
    assert metrics["failureSummary"]["modelRequests"] == 2
    assert metrics["failureSummary"]["validResponses"] == 1


def test_transport_and_missing_body_failures_are_categorized_separately(tmp_path):
    cases = [
        ("http", {"error": "HTTP 503: unavailable", "failureType": "http_error", "statusCode": 503}, "http_error"),
        ("timeout", {"error": "timed out", "rejected": "timeout"}, "timeout"),
        ("connection", {"error": "refused", "rejected": "connection_error"}, "connection_error"),
        ("missing", {"choices": []}, "missing_response_content"),
    ]
    for name, response, category in cases:
        root = tmp_path / name
        root.mkdir()
        datasets, labels = _condition_input_tree(root, [_row()])
        run_conditions(datasets, labels, root / "out", model="model", schema=response_schema(),
                       send=lambda _body, value=response: value, conditions=("A",), expected_rows=1)
        metrics = json.loads((root / "out/A/metrics.json").read_text(encoding="utf-8"))
        logged = json.loads((root / "out/A/model_io.jsonl").read_text(encoding="utf-8").splitlines()[0])
        assert metrics["evaluationStatus"] in {"FAILED_ALL_MODEL_REQUESTS", "FAILED_NO_VALID_RESPONSES"}
        assert metrics["notForModelComparison"] is True
        assert logged["responseCategory"] == category
        assert logged["responseEnvelope"] == response


def test_one_failed_abcd_condition_fails_the_whole_comparison(tmp_path):
    datasets, labels = _condition_input_tree(tmp_path, [_row(), _row()])
    count = 0

    def send(_body):
        nonlocal count
        count += 1
        if 5 <= count <= 6:  # C's two rows have no usable model output.
            return {"choices": [{"message": {"content": "invalid"}}]}
        return _valid_response()

    report = run_conditions(datasets, labels, tmp_path / "out", model="model", schema=response_schema(),
                            send=send, conditions=("A", "B", "C", "D"), expected_rows=2)
    assert report["conditionStatuses"]["C"] == "FAILED_NO_VALID_RESPONSES"
    assert report["conditionStatuses"]["A"] == "EVALUATED"
    assert report["conditionStatuses"]["B"] == "EVALUATED"
    assert report["conditionStatuses"]["D"] == "EVALUATED"
    assert report["overallStatus"] == "FAILED"


BASE_REV = "a09a35458c702b33eeacc393d103063234e8bc28"


def test_base_reference_requires_exact_base_alias_without_adapter(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "models").mkdir()
    (tmp_path / "models/qwen25-7b.revision").write_text(BASE_REV, encoding="ascii")
    base_state = {"alias": "qwen25-base", "baseRevision": BASE_REV, "adapterPath": None, "adapterHashes": {}}
    verified = evaluate_cp08_conditions._verify_base_reference("qwen25-base", base_state, None)
    assert verified["baseReferenceRun"] is True and verified["baseRevisionVerified"] == BASE_REV

    for model, state, manifest in [
        ("adguard-judge-v2-hybrid", base_state, None),
        ("qwen25-base", {**base_state, "baseRevision": "0" * 40}, None),
        ("qwen25-base", {**base_state, "adapterPath": "artifacts/x", "adapterHashes": {"a": "b"}}, None),
        ("qwen25-base", base_state, tmp_path / "m.json"),
    ]:
        try:
            evaluate_cp08_conditions._verify_base_reference(model, state, manifest)
        except evaluate_cp08_conditions.ConditionEvalError:
            continue
        raise AssertionError("base reference guard accepted an invalid run")


def test_fine_tuned_abcd_still_requires_frozen_manifest(tmp_path, monkeypatch, capsys):
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps(response_schema()), encoding="utf-8")
    monkeypatch.setattr(evaluate_cp08_conditions.engine, "require_served_model", lambda *a, **k: None)
    monkeypatch.setattr(evaluate_cp08_conditions, "_read_state", lambda *a, **k: {"alias": "qwen25-base"})
    code = evaluate_cp08_conditions.main([
        "--dataset-dir", str(tmp_path), "--labels-dir", str(tmp_path), "--out-dir", str(tmp_path / "out"),
        "--model", "qwen25-base", "--schema", str(schema), "--conditions", "A", "B"])
    assert code == 1 and "requires a frozen-model manifest" in capsys.readouterr().err
