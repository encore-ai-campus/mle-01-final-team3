import copy
import inspect
import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from scripts.cp07_evidence_gap_rules import fixed_results, gap_rules
from scripts.prepare_cp07_judge_experiment_sets import COT_INSTRUCTION as SCRIPT_COT, condition_messages
from src.model.build_finetune_data import make_job
from src.retrieval.search_snapshot import ReplaySearch, read_jsonl
from src.supervisor import experiment_options as options
from src.supervisor.fixed_review import judge_with_http, model_messages
from src.supervisor.retrieval_evidence import evaluate_with_search, retrieval_request, search_from_retrieval

SNAP = Path("data/data_evaluation/cot_react/judge_cp07_val64")
pytestmark = pytest.mark.skipif(not (SNAP / "initial_search/initial_search.jsonl").is_file(),
                                reason="고정 최초 검색 스냅샷이 없음")


def _rows():
    inputs = {r["id"]: r for r in map(json.loads, (SNAP / "inputs/judge_search_input.jsonl").read_text(encoding="utf-8").splitlines())}
    initial = read_jsonl(SNAP / "initial_search/initial_search.jsonl", "initial_search")
    retry = read_jsonl(SNAP / "diagnostics/retry_probe_annex_items.jsonl", "retry_search_probe")
    return inputs, initial, retry


def test_cot_instruction_is_the_experiment_instruction_and_baseline_is_untouched():
    assert options.COT_INSTRUCTION == SCRIPT_COT
    messages = [{"role": "system", "content": "시스템"}, {"role": "user", "content": "{}"}]
    original = copy.deepcopy(messages)
    assert options.apply_prompt_variant(messages, "baseline") is messages
    cot = options.apply_prompt_variant(messages, "cot")
    assert messages == original  # 복사본에만 붙인다
    assert cot == condition_messages(messages, "B")  # 실험 B 조건과 글자까지 같다
    with pytest.raises(ValueError):
        options.apply_prompt_variant(messages, "other")
    assert options.PROMPT_VARIANTS[0] == "baseline" and options.SUPPLEMENT_MODES[0] == "off"


def test_judge_default_request_is_the_production_request_and_cot_only_changes_system_prompt():
    inputs, initial, _ = _rows()
    row = inputs["M0234"]
    job = make_job(row)
    response = ReplaySearch(initial)(retrieval_request(job, date.fromisoformat(row["asOfDate"])))
    search = search_from_retrieval(response, job)
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        content = json.dumps({"sentenceId": "s1", "decision": "SUITABLE", "violationCode": None,
                              "rationale": "r", "evidenceIds": [], "caseIds": []})
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": content}}]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        judge_with_http(client, "http://x/v1", "m", job, search)
        judge_with_http(client, "http://x/v1", "m", job, search, prompt_variant="cot")
    base, cot = sent
    assert base["messages"] == model_messages(job.text, job.product_category, search)  # 기본 호출은 운영과 같다
    assert cot["messages"][1:] == base["messages"][1:]  # 사용자 메시지(근거 순서 포함)는 같다
    assert cot["messages"][0]["content"] == base["messages"][0]["content"] + options.COT_HEADER + options.COT_INSTRUCTION
    assert cot["response_format"] == base["response_format"]
    assert (cot["temperature"], cot["max_tokens"]) == (base["temperature"], base["max_tokens"]) == (0, 512)


def test_r3b_rule_matches_the_experiment_script_and_frozen_13_triggers():
    inputs, initial, retry = _rows()
    fired = {}
    for record in initial:
        row = inputs[record["sampleId"]]
        job = make_job(row)
        response = record["response"]
        fixed = search_from_retrieval(response, job).model_dump(mode="json")["results"]
        mine = options.r3b_gap(fixed)
        theirs = gap_rules(fixed_results(response, row))["R3b"]
        assert mine == {key: theirs[key] for key in ("fire", "headOnlyHo", "headChunkIds")}
        if mine["fire"]:
            fired[record["sampleId"]] = mine["headChunkIds"]
    assert len(fired) == 13
    assert fired == {rec["sampleId"]: rec["headChunkIds"] for rec in retry}  # 기존 보완 검색 probe의 머리행과 같다


def _setup(sample_id):
    inputs, initial, retry = _rows()
    row = inputs[sample_id]
    job = make_job(row)
    as_of = date.fromisoformat(row["asOfDate"])
    request = retrieval_request(job, as_of)
    return job, as_of, request, ReplaySearch(initial), ReplaySearch(retry)


def test_supplement_calls_lookup_once_keeps_initial_order_and_dedupes():
    job, as_of, request, initial, retry = _setup("M0234")
    calls = []

    def lookup(query, heads):
        calls.append((query["requestId"], heads))
        return retry(query)

    supplement = options.R3bSupplement(lookup)
    payload = initial(request)
    merged = supplement(job, request, payload)
    trace = supplement.traces[0]
    assert len(calls) == 1 and trace["calls"] == 1 and trace["outcome"] == "SUPPLEMENTED"
    assert calls[0][0].endswith(":retry1") and trace["headChunkIds"] == calls[0][1]
    n = len(payload["results"])
    assert [r["chunkId"] for r in merged["results"][:n]] == [r["chunkId"] for r in payload["results"]]  # 최초 순서 보존
    keys = [(r["evidenceType"], r["chunkId"]) for r in merged["results"]]
    assert len(keys) == len(set(keys)) and trace["newUniqueLegalResultCount"] == len(merged["results"]) - n > 0


def test_supplement_does_not_fire_without_r3b_and_never_calls_lookup():
    inputs, initial_records, _ = _rows()
    quiet = next(r for r in initial_records
                 if not options.r3b_gap(search_from_retrieval(r["response"], make_job(inputs[r["sampleId"]]))
                                        .model_dump(mode="json")["results"])["fire"])
    job, _, request, initial, _ = _setup(quiet["sampleId"])
    supplement = options.R3bSupplement(lambda *_: pytest.fail("보완 검색을 호출하면 안 됨"))
    payload = initial(request)
    assert supplement(job, request, payload) is payload
    assert supplement.traces[0]["outcome"] == "NOT_TRIGGERED" and supplement.traces[0]["calls"] == 0


def test_lookup_failure_continues_with_initial_evidence_and_is_recorded():
    job, _, request, initial, _ = _setup("M0234")

    def broken(*_):
        raise TimeoutError("검색기 응답 없음")

    supplement = options.R3bSupplement(broken)
    payload = initial(request)
    assert supplement(job, request, payload) is payload
    trace = supplement.traces[0]
    assert trace["outcome"] == "LOOKUP_FAILED" and trace["calls"] == 1 and "TimeoutError" in trace["error"]


def test_failed_retry_response_keeps_initial_results():
    job, _, request, initial, retry = _setup("M0234")
    payload = initial(request)

    def failed(query, heads):
        response = retry(query)
        response = copy.deepcopy(response)
        response["status"] = "FAILED"
        response["results"] = []
        response["targetStatuses"] = {t: {"status": "FAILED", "count": 0, "failure": None} for t in response["targetStatuses"]}
        return response

    supplement = options.R3bSupplement(failed)
    merged = supplement(job, request, payload)
    assert [r["chunkId"] for r in merged["results"]] == [r["chunkId"] for r in payload["results"]]
    assert supplement.traces[0]["outcome"] == "RETRY_FAILED_CONTINUED"


class _Stop(Exception):
    """판정 모델을 부르지 않고 judge에 전달된 근거만 확인하기 위한 중단."""


def _evidence_seen_by_judge(sample_id, use_supplement):
    job, as_of, request, initial, retry = _setup(sample_id)
    seen = []

    def judge(job_, search_):
        seen.append([item.result_id for item in search_.results])
        raise _Stop

    supplement = options.R3bSupplement(lambda q, h: retry(q)) if use_supplement else None
    with pytest.raises(_Stop):
        if supplement is None:
            evaluate_with_search(job, initial, judge, as_of)  # 옵션을 주지 않은 기본 호출
        else:
            evaluate_with_search(job, initial, judge, as_of, supplement=supplement)
    return seen[0], supplement


def test_evaluate_with_search_default_is_unchanged_and_supplement_feeds_merged_evidence_to_judge():
    base_ids, _ = _evidence_seen_by_judge("M0234", use_supplement=False)
    merged_ids, supplement = _evidence_seen_by_judge("M0234", use_supplement=True)
    assert merged_ids[:len(base_ids)] == base_ids and len(merged_ids) > len(base_ids)  # 최초 근거·순서 뒤에만 추가
    assert supplement.traces[0]["calls"] == 1


def test_supplement_interface_has_no_label_input():
    assert list(inspect.signature(options.R3bSupplement.__call__).parameters) == ["self", "job", "request", "payload"]
    assert list(inspect.signature(options.r3b_gap).parameters) == ["fixed_results"]
