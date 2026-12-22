"""심의 그래프의 상태 전이 경로와 종료 조건 (GraphRAG 추론 엔진 산출물 2.4 검증).

결과만 보지 않고 어느 노드를 어떤 순서로 지났는지 확인한다.
graph.stream(stream_mode="updates")는 노드가 끝날 때마다 {노드 이름: State 변경}을 준다.
"""

import time

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from src.supervisor.fixed_review import InvalidModelOutput, ModelUnavailable
from src.supervisor.review_graph import build_review_graph, thread_config
from src.supervisor.review_plan import LLM_STRATEGY, RULE_STRATEGY
from src.supervisor.review_retry import RetryPolicy, make_hop_augmenter
from test_agent_retrieval_evidence import law_judge, make_job, unused_judge
from test_review_retry import (AS_OF, CITED, LAW_CHUNK, fake_hop_items, found_law, no_law, planner_picking,
                               raise_error, recorded, search_by)

START = {"as_of": AS_OF.isoformat()}


def path(graph, start=START, config=None):
    """지나간 노드 이름 순서와 마지막 State."""
    visited = [node for update in graph.stream(start, config, stream_mode="updates") for node in update]
    return visited, graph.get_state(config).values if config else None


def run(job=None, search=lambda request: recorded(), judge=law_judge, start=START, **options):
    job = job or make_job()
    saver = InMemorySaver()
    graph = build_review_graph(job, search, judge, checkpointer=saver, **options)
    return path(graph, start, thread_config(job))


# ── 상태 전이·분기: 설계된 순서대로 지나간다 ───────────────────────────

def test_basic_flow_search_evidence_judge_check():
    visited, state = run()
    assert visited == ["search", "to_evidence", "judge", "check"]
    assert state["completion"]["runStatus"] == "SUCCEEDED"


def test_plan_runs_first_when_planner_given():
    visited, state = run(planner=planner_picking(LLM_STRATEGY), search_with=lambda s: (lambda request: recorded()))
    assert visited == ["plan", "search", "to_evidence", "judge", "check"]
    assert state["plan"]["strategy"] == LLM_STRATEGY


def test_supplement_runs_between_search_and_evidence():
    visited, _ = run(supplement=lambda job, request, payload: payload)
    assert visited == ["search", "supplement", "to_evidence", "judge", "check"]


def test_rescue_branch_when_rule_strategy_finds_no_law():
    used = []
    visited, state = run(planner=planner_picking(RULE_STRATEGY),
                         search_with=search_by({RULE_STRATEGY: no_law(), LLM_STRATEGY: recorded()}, used))
    assert visited == ["plan", "search", "rescue", "to_evidence", "judge", "check"]
    assert used == [RULE_STRATEGY, LLM_STRATEGY]
    assert state["completion"]["runStatus"] == "SUCCEEDED"


def test_retry_loop_branch_repeats_until_no_new_provision():
    calls = []
    visited, state = run(search=lambda request: pytest.fail("search_with를 써야 합니다."),
                         planner=planner_picking(LLM_STRATEGY),
                         search_with=search_by({LLM_STRATEGY: found_law()}, []),
                         retry=RetryPolicy(limit=2),
                         hop=make_hop_augmenter(fake_hop_items({LAW_CHUNK: [CITED]}, calls)))
    # 1회차에 인용 조항이 붙고, 2회차에서 더 붙을 조항이 없어 판정으로 넘어간다
    assert visited == ["plan", "search", "retry", "retry", "to_evidence", "judge", "check"]
    assert [entry["added"] for entry in state["retry_log"]] == [[CITED], []]


def test_retry_reuses_saved_search_and_skips_plan_and_search():
    first_job, saver = make_job(), InMemorySaver()
    first = build_review_graph(first_job, lambda request: recorded(), law_judge, checkpointer=saver)
    first.invoke(START, thread_config(first_job))
    payload = first.get_state(thread_config(first_job)).values["payload"]

    visited, state = run(job=make_job(runId="run_ret_002"), search=lambda request: pytest.fail("다시 찾으면 안 됩니다."),
                         planner=lambda job: pytest.fail("계획도 건너뛴다"), start={**START, "payload": payload})
    assert visited == ["to_evidence", "judge", "check"]
    assert state["completion"]["runStatus"] == "SUCCEEDED"


# ── 비정상 종료: 실패가 정해지면 남은 단계를 건너뛰고 끝난다 ───────────────

def test_search_error_ends_right_after_search():
    visited, state = run(search=raise_error, judge=unused_judge)
    assert visited == ["search"]
    assert state["completion"]["error"]["code"] == "SEARCH_FAILED"


def test_attachment_ends_before_calling_search():
    job = make_job(attachments=[{"attachmentId": "att_001", "filename": "a.pdf",
                                 "url": "https://backend.example.invalid/f"}])
    visited, state = run(job=job, search=lambda request: pytest.fail("검색하면 안 됩니다."), judge=unused_judge)
    assert visited == ["search"]
    assert state["completion"]["error"]["code"] == "INVALID_INPUT"


def test_deadline_stops_without_completion():
    visited, state = run(search=lambda request: pytest.fail("검색하면 안 됩니다."), judge=unused_judge,
                         deadline=time.monotonic() - 1)
    assert visited == ["search"]
    assert state["timed_out"] is True and "completion" not in state


# ── 판정 모델 실패: 예외가 그래프 밖으로 새지 않고 실패 코드로 끝난다 ─────────

def _unreachable(job, evidence):
    raise httpx.ConnectError("판정 모델 서버에 연결할 수 없음")


def _not_configured(job, evidence):
    raise ModelUnavailable


def _garbled(job, evidence):
    raise InvalidModelOutput


@pytest.mark.parametrize(("judge", "code"), [
    (_unreachable, "MODEL_FAILED"),
    (_not_configured, "MODEL_FAILED"),
    (_garbled, "INVALID_MODEL_OUTPUT"),
])
def test_judge_failure_ends_with_error_code_and_keeps_search_for_retry(judge, code):
    visited, state = run(judge=judge)
    assert visited == ["search", "to_evidence", "judge", "check"]
    assert state["completion"]["runStatus"] == "FAILED"
    assert state["completion"]["error"]["code"] == code
    assert state["review_flags"] == []           # 실패한 실행에는 점검 표시를 붙이지 않는다
    assert state["payload"]["status"] == "FOUND"  # 검색 결과는 남아 재시도가 이어 쓸 수 있다


def test_check_error_keeps_judged_completion(monkeypatch):
    def broken(*args):
        raise RuntimeError("점검 규칙 오류")

    monkeypatch.setattr("src.supervisor.review_graph.check_report", broken)
    visited, state = run()
    assert visited == ["search", "to_evidence", "judge", "check"]
    assert state["completion"]["runStatus"] == "SUCCEEDED"  # 점검만 건너뛰고 판정 결과는 그대로 보낸다
    # 판정 단계가 이미 붙인 표시(예: LAW_VALIDITY_UNKNOWN)만 남고, 점검 규칙의 표시는 더해지지 않는다
    assert state["review_flags"] == (state["completion"]["report"].get("legalCheckFlags") or [])
