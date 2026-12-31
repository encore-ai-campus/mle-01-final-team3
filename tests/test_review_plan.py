"""심의 계획 단계("검토 방식 정하기"): 고정 규칙, 기본 계획 대체, 근거 0건 안전장치, OpenAI 상한."""

import json
from datetime import date

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from src.retrieval.evidence_contract import SearchResult
from src.supervisor.review_graph import evaluate_with_graph, thread_config
from src.supervisor.review_plan import (LLM_STRATEGY, OPENAI_LIMIT, PLAN_RULES_VERSION, RULE_STRATEGY, default_plan,
                                        legal_result_count, make_plan, needs_rescue, plan_review)
from test_agent_retrieval_evidence import ADAPTER_RECORD, LAW_CHUNK, law_judge, make_job, response, result

AS_OF = date(2026, 12, 1)


def recorded():
    return SearchResult.model_validate(json.loads(ADAPTER_RECORD.read_text(encoding="utf-8"))["response"])


def no_law():
    """사례만 있고 법령 근거는 0건인 검색 응답."""
    return SearchResult.model_validate(response([result("e25157ee2a78cbf1:R005006", "REFERENCE_CASE")],
                                                targets={"LEGAL_PROVISION": "NO_MATCH", "REFERENCE_CASE": "FOUND"}))


def planner_for(strategy=LLM_STRATEGY, supplement=True, rule=make_plan):
    return lambda job: plan_review(job, strategy, supplement, planner=rule)


def test_plan_v1_turns_on_supplement_and_keeps_configured_strategy():
    plan = make_plan(make_job(), LLM_STRATEGY, True)
    assert plan["version"] == PLAN_RULES_VERSION
    assert plan["strategy"] == LLM_STRATEGY and plan["supplement"] is True and plan["reflection"] is False
    assert plan["llmAllowed"] is True and plan["fallback"] is False
    json.dumps(plan, ensure_ascii=False)  # 체크포인터에 저장할 수 있다
    assert make_plan(make_job(), LLM_STRATEGY, False)["supplement"] is False


def test_planner_error_or_delay_falls_back_to_default_plan():
    def broken(job, strategy, supplement):
        raise RuntimeError("규칙 오류")

    plan = plan_review(make_job(), LLM_STRATEGY, True, planner=broken)
    assert plan == default_plan(LLM_STRATEGY, True, fallback=True, reason="계획 실패: 기본 계획")

    ticks = iter([0.0, 10.0])
    slow = plan_review(make_job(), LLM_STRATEGY, True, clock=lambda: next(ticks))
    assert slow["fallback"] is True and slow["strategy"] == LLM_STRATEGY  # 늦어도 심의는 기본 계획으로 계속


def test_plan_cannot_pick_openai_when_operator_turned_it_off():
    def wants_llm(job, strategy, supplement):
        return {**default_plan(strategy, supplement), "strategy": LLM_STRATEGY}

    plan = plan_review(make_job(), RULE_STRATEGY, True, planner=wants_llm)
    assert plan["strategy"] == RULE_STRATEGY and plan["fallback"] is True and plan["llmAllowed"] is False

    def unknown(job, strategy, supplement):
        return {**default_plan(strategy, supplement), "strategy": "guarded_v8"}

    assert plan_review(make_job(), LLM_STRATEGY, True, planner=unknown)["strategy"] == LLM_STRATEGY


def test_openai_limit_is_one_and_rescue_needs_room_in_search_budget():
    assert OPENAI_LIMIT == 1
    picked_rule = {**default_plan(LLM_STRATEGY, True), "strategy": RULE_STRATEGY}  # B단계에서 v17을 고른 경우
    empty = json.loads(no_law().model_dump_json(by_alias=True))
    assert legal_result_count(empty) == 0
    assert needs_rescue(picked_rule, empty, openai_used=0)
    assert not needs_rescue(picked_rule, empty, openai_used=1)  # 검색 상한 1회를 이미 썼다
    assert not needs_rescue(default_plan(LLM_STRATEGY, True), empty, 0)  # 이미 LLM 전략으로 찾았다
    assert not needs_rescue(default_plan(RULE_STRATEGY, True), empty, 0)  # 운영자가 OpenAI를 껐다
    assert not needs_rescue(picked_rule, {**empty, "status": "FAILED"}, 0)


def test_graph_with_plan_v1_gives_same_completion_and_saves_plan():
    saver, job = InMemorySaver(), make_job()
    expected = evaluate_with_graph(make_job(), lambda request: recorded(), law_judge, AS_OF)
    completion = evaluate_with_graph(job, lambda request: recorded(), law_judge, AS_OF, planner=planner_for(),
                                     checkpointer=saver)
    assert completion == expected
    saved = saver.get_tuple(thread_config(job)).checkpoint["channel_values"]
    assert saved["plan"]["version"] == PLAN_RULES_VERSION


def test_plan_decides_whether_supplement_runs():
    calls = []

    def supplement(job, request, payload):
        calls.append(job.run_id)
        return payload

    evaluate_with_graph(make_job(), lambda request: recorded(), law_judge, AS_OF, supplement=supplement,
                        planner=planner_for(supplement=True))
    evaluate_with_graph(make_job(runId="run_ret_002"), lambda request: recorded(), law_judge, AS_OF,
                        supplement=supplement, planner=planner_for(supplement=False))
    assert calls == ["run_ret_001"]


def test_zero_legal_evidence_searches_once_more_with_llm_strategy():
    def picks_rule(job, strategy, supplement):
        return {**default_plan(strategy, supplement), "strategy": RULE_STRATEGY}

    used = []

    def search_with(strategy):
        def search(request):
            used.append(strategy)
            return no_law() if strategy == RULE_STRATEGY else recorded()
        return search

    completion = evaluate_with_graph(make_job(), lambda request: pytest.fail("search_with를 써야 합니다."), law_judge,
                                     AS_OF, planner=planner_for(rule=picks_rule), search_with=search_with)
    assert used == [RULE_STRATEGY, LLM_STRATEGY]  # 한 번만 더 찾는다
    assert completion["runStatus"] == "SUCCEEDED"


def test_no_rescue_when_already_searched_with_llm():
    used = []

    def search_with(strategy):
        def search(request):
            used.append(strategy)
            return no_law()
        return search

    evaluate_with_graph(make_job(), lambda request: no_law(), law_judge, AS_OF, planner=planner_for(),
                        search_with=search_with)
    assert used == [LLM_STRATEGY]  # 근거 0건이어도 다시 찾지 않고 지금처럼 '근거 없음'으로 판정에 넘긴다


def test_retry_reuse_skips_plan_too():
    saver, first, retry = InMemorySaver(), make_job(), make_job(runId="run_ret_002")
    evaluate_with_graph(first, lambda request: recorded(), law_judge, AS_OF, planner=planner_for(), checkpointer=saver)
    completion = evaluate_with_graph(retry, lambda request: pytest.fail("검색하면 안 됩니다."), law_judge, AS_OF,
                                     planner=lambda job: pytest.fail("계획도 다시 세우지 않습니다."),
                                     checkpointer=saver, previous_run_id=first.run_id,
                                     active_index_version=recorded().indexVersion)
    assert completion["runStatus"] == "SUCCEEDED"


def test_worker_strategy_switch_only_between_v17_pair():
    from types import SimpleNamespace
    from src.supervisor.review_worker import _strategy_switch

    service = SimpleNamespace(legal_strategy=LLM_STRATEGY)
    seen = []

    def search(request, **kwargs):
        seen.append(service.legal_strategy)
        return "ok"

    switch = _strategy_switch(service, search, LLM_STRATEGY)
    assert switch(LLM_STRATEGY) is search
    assert switch(RULE_STRATEGY)({"q": 1}) == "ok"
    assert seen == [RULE_STRATEGY] and service.legal_strategy == LLM_STRATEGY  # 끝나면 원래 전략으로 돌린다
    assert _strategy_switch(service, search, "guarded_v8")(RULE_STRATEGY) is search
