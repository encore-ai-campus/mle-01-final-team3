import json

from scripts.prepare_cp07_judge_experiment_sets import (
    condition_messages,
    pair_validation_rows,
    react_controller_trace,
    snapshot_paths,
)


def test_condition_prompts_control_variables_without_appending_react_controller_trace():
    request = {"sentenceId": "s1", "text": "문구", "productCategory": "GENERAL_FOOD", "evidence": []}
    baseline = [
        {"role": "system", "content": "운영 판정 시스템 지시"},
        {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
    ]
    trace = react_controller_trace(True, ["chunk-head"], 3, "FOUND")

    prompts = {
        condition: condition_messages(baseline, condition, trace)
        for condition in ("A", "B", "C", "D")
    }

    assert prompts["A"] == baseline
    assert "다음 순서로 근거를 검토" in prompts["B"][0]["content"]
    assert prompts["C"] == prompts["A"]
    assert "다음 순서로 근거를 검토" in prompts["D"][0]["content"]
    assert prompts["D"] == prompts["B"]
    assert all("annex_item_search" not in prompt[0]["content"] for prompt in prompts.values())
    assert all(prompt[-1] == baseline[-1] for prompt in prompts.values())


def test_react_supplement_changes_only_evidence_and_keeps_classifier_prompt():
    baseline = [{"role": "system", "content": "judge"},
                {"role": "user", "content": json.dumps({"text": "x", "evidence": [{"id": "old"}]})}]
    supplemented = [{"role": "system", "content": "judge"},
                    {"role": "user", "content": json.dumps({"text": "x", "evidence": [{"id": "old"}, {"id": "new"}]})}]
    trace = react_controller_trace(True, ["head"], 1, "FOUND")

    a = condition_messages(baseline, "A")
    c = condition_messages(supplemented, "C", trace)

    assert a[0] == c[0]
    assert "annex_item_search" in trace
    assert "annex_item_search" not in c[0]["content"]


def test_react_trace_contains_only_search_observation_and_action_metadata():
    trace = react_controller_trace(True, ["head-a", "head-b"], 2, "FOUND")

    assert "R3b" in trace
    assert "annex_item_search" in trace
    assert "head-a" in trace and "head-b" in trace
    assert "2개" in trace
    assert all(field not in trace for field in ("decision", "violationCode", "evidenceIds", "rationale"))


def test_pair_validation_rows_keeps_input_and_answer_targets_separate():
    inputs = [{"id": "val-1", "text": "문구"}]
    targets = [{"id": "val-1", "decision": "UNSUITABLE", "rationale": "answer only"}]

    pairs = pair_validation_rows(inputs, targets)

    assert pairs == [(inputs[0], targets[0])]
    assert "decision" not in pairs[0][0]
    assert "rationale" not in pairs[0][0]


def test_snapshot_paths_accepts_cp08_frozen_flat_layout_without_live_search(tmp_path):
    (tmp_path / "initial_search.jsonl").write_text("{}\n", encoding="utf-8")
    (tmp_path / "r3b_annex_items_probe.jsonl").write_text("{}\n", encoding="utf-8")

    initial, retry = snapshot_paths(tmp_path)

    assert initial.name == "initial_search.jsonl"
    assert retry.name == "r3b_annex_items_probe.jsonl"


def test_snapshot_paths_retains_existing_nested_layout(tmp_path):
    (tmp_path / "initial_search").mkdir()
    (tmp_path / "diagnostics").mkdir()
    (tmp_path / "initial_search" / "initial_search.jsonl").write_text("{}\n", encoding="utf-8")
    (tmp_path / "diagnostics" / "retry_probe_annex_items.jsonl").write_text("{}\n", encoding="utf-8")

    initial, retry = snapshot_paths(tmp_path)

    assert initial.parent.name == "initial_search"
    assert retry.parent.name == "diagnostics"
