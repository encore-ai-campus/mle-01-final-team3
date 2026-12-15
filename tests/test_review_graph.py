"""LangGraph 심의 그래프 뼈대: 기존 evaluate_with_search()와 같은 결과를 내는지 확인한다."""

import json
from datetime import date
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from src.retrieval.evidence_contract import SearchResult
from src.retrieval.progress import make_event
from src.supervisor.retrieval_evidence import evaluate_with_search
from src.supervisor.review_graph import NODES, build_review_graph, evaluate_with_graph, thread_config
from test_agent_retrieval_evidence import (ADAPTER_RECORD, LAW_CHUNK, law_judge, make_job, response, result,
                                           unused_judge)

AS_OF = date(2026, 12, 1)


def recorded():
    return SearchResult.model_validate(json.loads(ADAPTER_RECORD.read_text(encoding="utf-8"))["response"])


def test_graph_gives_same_completion_as_existing_flow():
    job = make_job()
    expected = evaluate_with_search(job, lambda request: recorded(), law_judge, AS_OF)
    actual = evaluate_with_graph(job, lambda request: recorded(), law_judge, AS_OF)
    assert actual["runStatus"] == "SUCCEEDED", actual
    assert actual == expected
    assert actual["report"]["findings"][0]["sources"][0]["chunkId"] == LAW_CHUNK


@pytest.mark.parametrize(("status", "targets"), [
    ("FAILED", {"LEGAL_PROVISION": "FAILED", "REFERENCE_CASE": "FAILED"}),
    ("NO_MATCH", {"LEGAL_PROVISION": "NO_MATCH", "REFERENCE_CASE": "NO_MATCH"}),
    ("FOUND", {"LEGAL_PROVISION": "NO_MATCH", "REFERENCE_CASE": "FOUND"}),
])
def test_graph_failure_codes_match_existing_flow(status, targets):
    results = [result(LAW_CHUNK)] if targets["LEGAL_PROVISION"] == "FOUND" else []
    found = response(results, status=status, targets=targets)
    expected = evaluate_with_search(make_job(), lambda request: found, unused_judge, AS_OF)
    assert evaluate_with_graph(make_job(), lambda request: found, unused_judge, AS_OF) == expected


def raise_error(request):
    raise RuntimeError("색인 없음")


@pytest.mark.parametrize("search", [raise_error, lambda request: {"schemaVersion": "1.0"}])
def test_search_errors_end_graph_before_judging(search):
    completion = evaluate_with_graph(make_job(), search, unused_judge, AS_OF)
    assert completion["error"]["code"] == "SEARCH_FAILED"


def test_attachments_are_rejected_before_searching():
    job = make_job(attachments=[{"attachmentId": "att_001", "filename": "a.pdf",
                                 "url": "https://backend.example.invalid/f"}])
    completion = evaluate_with_graph(job, lambda request: pytest.fail("검색하면 안 됩니다."), unused_judge, AS_OF)
    assert completion["error"]["code"] == "INVALID_INPUT"


def test_supplement_node_runs_only_when_given_and_its_payload_is_used():
    calls = []

    def supplement(job, request, payload):
        calls.append((request["requestId"], payload["status"]))
        return payload  # 보완 결과가 최초 응답과 같은 경우

    job = make_job()
    expected = evaluate_with_search(job, lambda request: recorded(), law_judge, AS_OF, supplement=supplement)
    actual = evaluate_with_graph(job, lambda request: recorded(), law_judge, AS_OF, supplement=supplement)
    assert actual == expected and len(calls) == 2 and calls[0] == calls[1]

    assert "supplement" in build_review_graph(job, raise_error, unused_judge, supplement=supplement).get_graph().nodes
    assert "supplement" not in build_review_graph(job, raise_error, unused_judge).get_graph().nodes


def test_supplement_error_becomes_search_failed():
    def broken(job, request, payload):
        raise RuntimeError("보완 검색 고장")

    completion = evaluate_with_graph(make_job(), lambda request: recorded(), unused_judge, AS_OF, supplement=broken)
    assert completion["error"]["code"] == "SEARCH_FAILED"


class _Callable:
    """ProgressSink처럼 호출(on_progress)과 emit을 모두 받는 테스트용 통로."""

    def __init__(self, events):
        self.events = events
        self.emit = lambda step, status="DONE", **kw: events.append(make_event(step, status, **kw))

    def __call__(self, event):
        self.events.append(event)


def test_progress_events_keep_existing_order():
    def search(request, on_progress=None):
        on_progress(make_event("QUERY_EXPANDED", data={"queries": []}))
        return recorded()

    old, new = [], []
    evaluate_with_search(make_job(), search, law_judge, AS_OF, on_progress=_Callable(old))
    completion = evaluate_with_graph(make_job(), search, law_judge, AS_OF, on_progress=_Callable(new))
    assert completion["runStatus"] == "SUCCEEDED"
    assert [e["step"] for e in new] == [e["step"] for e in old] == ["QUERY_EXPANDED", "JUDGING", "JUDGED"]
    assert new[-1]["data"] == old[-1]["data"]


def test_search_failure_marks_judged_skipped():
    events = []
    completion = evaluate_with_graph(make_job(), lambda request, on_progress=None: raise_error(request),
                                     unused_judge, AS_OF, on_progress=_Callable(events))
    assert completion["error"]["code"] == "SEARCH_FAILED"
    assert events[-1]["step"] == "JUDGED" and events[-1]["status"] == "SKIPPED"


def test_checkpointer_saves_state_under_run_id():
    job = make_job()
    saver = InMemorySaver()
    graph = build_review_graph(job, lambda request: recorded(), law_judge, checkpointer=saver)
    graph.invoke({"as_of": AS_OF.isoformat()}, thread_config(job))

    saved = graph.get_state(thread_config(job)).values
    assert thread_config(job)["configurable"]["thread_id"] == "run_ret_001"
    assert saved["completion"]["runStatus"] == "SUCCEEDED"
    assert saved["request"]["requestId"] == "run_ret_001:s1"
    assert {"payload", "evidence"} <= saved.keys()
    json.dumps(saved, ensure_ascii=False)  # State는 JSON으로 저장할 수 있는 값만 둔다


def test_graph_has_expected_nodes():
    nodes = build_review_graph(make_job(), raise_error, unused_judge, supplement=lambda *a: a[2]).get_graph().nodes
    assert set(NODES) <= set(nodes)


def _run_one_completion(use_graph: bool):
    from src.supervisor.review_worker import run_one

    job, saved = make_job(), []

    class Store:
        def pending_completion(self, run_id):
            return None

        def claim_review(self, run_id):
            return job

        def mark_completed(self, run_id, status, completion):
            saved.append(completion)
            return True

        def mark_delivered(self, run_id):
            pass

    options = {"use_graph": True} if use_graph else {}
    assert run_one(Store(), job.run_id, None, law_judge, lambda run_id, payload: None,
                   lambda request: recorded(), **options)
    return saved[0]


def test_run_one_with_graph_switch_gives_same_completion():
    graph = _run_one_completion(use_graph=True)
    assert graph["runStatus"] == "SUCCEEDED"
    assert graph == _run_one_completion(use_graph=False)
