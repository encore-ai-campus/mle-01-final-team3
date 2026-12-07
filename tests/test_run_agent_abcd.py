import argparse
import json
from pathlib import Path

import httpx
import pytest

from scripts import run_agent_abcd as runner
from scripts.analyze_agent_vs_direct import input_diff
from src.supervisor import experiment_options as options

PACKAGE = Path("../mle-01-final-team3-exp-cp07-lora-v2/tmp/cp08_lora_v2_hybrid_20261206/runpod_upload_cp08_base_abcd_20261207")
SNAP = Path("data/data_evaluation/cot_react/judge_cp07_val64")
pytestmark = pytest.mark.skipif(
    not (PACKAGE / "experiment_conditions/per_case_experiment_manifest.jsonl").is_file()
    or not (SNAP / "initial_search/initial_search.jsonl").is_file(),
    reason="고정 조건 파일 또는 검색 스냅샷이 없음")


def _gold_texts():
    rows = [json.loads(line) for line in (PACKAGE / "evaluation_labels/validation_targets.jsonl").read_text(encoding="utf-8").splitlines()]
    return [r for r in rows]


def _args(tmp_path, ids, conditions, handler, mode="replay"):
    env = tmp_path / "env"
    env.write_text("AGENT_MODEL_BASE_URL=http://mock/v1\nAGENT_MODEL_NAME=mock-model\nAGENT_MODEL_API_KEY=k\n", encoding="utf-8")
    return argparse.Namespace(
        dataset_dir=PACKAGE / "experiment_conditions", labels_dir=PACKAGE / "evaluation_labels", snapshot_dir=SNAP,
        out_dir=tmp_path / "out", mode=mode, conditions=conditions, ids=ids, compare_dir=None, env_file=env,
        index_version=None, legal_strategy="guarded_v8", no_graph=False,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def _ok(request, decision="SUITABLE"):
    content = json.dumps({"sentenceId": "s1", "decision": decision, "violationCode": None, "rationale": "r",
                          "evidenceIds": [], "caseIds": []})
    return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": content}}],
                                     "usage": {"prompt_tokens": 100, "completion_tokens": 20}})


def _run(tmp_path, ids, conditions, handler):
    out = runner.run_agent_path(_args(tmp_path, ids, conditions, handler))
    summary = json.loads((out / "agent_summary.json").read_text(encoding="utf-8"))
    return out, summary


def test_prompt_selection_supplement_and_no_label_leak(tmp_path):
    sent, golds = [], _gold_texts()
    secrets = [g["completion"]["rationale"] for g in golds if isinstance(g.get("completion"), dict)] or \
              [g.get("rationale") for g in golds if g.get("rationale")]

    def handler(request):
        sent.append(json.loads(request.content))
        return _ok(request)

    out, summary = _run(tmp_path, ["M0234", "M0255"], ["A", "B", "C"], handler)
    calls = [json.loads(line) for line in (out / "agent_model_calls.jsonl").read_text(encoding="utf-8").splitlines()]
    by = {(c["id"], c["condition"]): c["call"]["request"] for c in calls}
    assert options.COT_HEADER not in by["M0234", "A"]["messages"][0]["content"]
    assert options.COT_HEADER in by["M0234", "B"]["messages"][0]["content"]
    # C: R3b 발동 표본은 최초 근거 뒤에 보완 근거가 붙고, 미발동 표본은 A와 같은 요청이다
    ev = lambda r: [e["id"] for e in json.loads(r["messages"][-1]["content"])["evidence"]]  # noqa: E731
    assert ev(by["M0234", "C"])[:len(ev(by["M0234", "A"]))] == ev(by["M0234", "A"]) and len(ev(by["M0234", "C"])) > len(ev(by["M0234", "A"]))
    assert by["M0255", "C"] == by["M0255", "A"]
    assert summary["supplementCalls"]["C"] == 1  # 표본당 최대 1회
    assert summary["supplementOutcomes"]["C"] == {"SUPPLEMENTED": 1, "NOT_TRIGGERED": 1}
    assert all(str(s) not in json.dumps(body, ensure_ascii=False) for body in sent for s in secrets if s)  # 정답 문장이 요청에 없음
    assert summary["overallStatus"] == "COMPLETED"


def test_baseline_condition_a_has_no_supplement_and_scores_every_row(tmp_path):
    out, summary = _run(tmp_path, ["M0234", "M0255"], ["A"], lambda r: _ok(r))
    metrics = json.loads((out / "scored/A/metrics.json").read_text(encoding="utf-8"))
    assert metrics["metrics"]["samples"] == 2 and metrics["metrics"]["modelCalls"] == 2
    assert "supplementCalls" not in summary or "A" not in summary["supplementCalls"]


def test_model_failure_row_keeps_evaluation_denominator_and_is_not_guarded_as_success(tmp_path):
    state = {"n": 0}

    def handler(request):
        state["n"] += 1
        return httpx.Response(500, json={"error": "boom"}) if state["n"] == 1 else _ok(request)

    out, summary = _run(tmp_path, ["M0234", "M0255"], ["A"], handler)
    metrics = json.loads((out / "scored/A/metrics.json").read_text(encoding="utf-8"))["metrics"]
    assert metrics["samples"] == 2  # 실패 표본도 분모에 남는다
    assert sum(summary["agentStatusCounts"]["A"].values()) == 2 and "SUCCEEDED" in summary["agentStatusCounts"]["A"]
    assert summary["agentStatusCounts"]["A"].get("SUCCEEDED", 0) == 1
    assert summary["scorerVsAgentGuardMismatches"] == []


def test_guardrail_rejects_invented_evidence_id_like_production(tmp_path):
    def handler(request):
        content = json.dumps({"sentenceId": "s1", "decision": "UNSUITABLE", "violationCode": "1-가", "rationale": "r",
                              "evidenceIds": ["law:없는:근거"], "caseIds": []})
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": content}}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1}})

    out, summary = _run(tmp_path, ["M0255"], ["A"], handler)
    assert summary["agentStatusCounts"]["A"].get("SUCCEEDED", 0) == 0  # 후보에 없는 근거 ID는 Agent가 거부한다
    assert summary["scorerVsAgentGuardMismatches"] == []  # 채점기도 같은 판정


def test_existing_output_dir_is_never_overwritten(tmp_path):
    args = _args(tmp_path, ["M0255"], ["A"], lambda r: _ok(r))
    args.out_dir.mkdir()
    with pytest.raises(SystemExit):
        runner.run_agent_path(args)


def test_input_diff_separates_context_evidence_and_settings():
    prompt = [{"role": "system", "content": "s"}, {"role": "user", "content": json.dumps(
        {"context": "", "evidence": [{"id": "a"}, {"id": "b"}], "claim": "x"})}]
    same = {"messages": prompt}
    assert input_diff(same, prompt)["diffFields"] == []
    other_ctx = {"messages": [prompt[0], {"role": "user", "content": json.dumps(
        {"context": "상품", "evidence": [{"id": "a"}, {"id": "b"}], "claim": "x"})}]}
    assert input_diff(other_ctx, prompt)["diffFields"] == ["context"]
    swapped = {"messages": [prompt[0], {"role": "user", "content": json.dumps(
        {"context": "", "evidence": [{"id": "b"}, {"id": "a"}], "claim": "x"})}]}
    assert input_diff(swapped, prompt)["diffFields"] == ["evidenceIdsOrOrder"]
    assert input_diff(None, prompt)["diffFields"] == ["NO_AGENT_REQUEST"]
