"""LangGraph 심의 그래프 뼈대: 기존 evaluate_with_search()와 같은 결과를 내는지 확인한다."""

import json
import time
from datetime import date
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from src.retrieval.evidence_contract import SearchResult
from src.retrieval.progress import make_event
from src.supervisor.retrieval_evidence import evaluate_with_search, retrieval_request
from src.supervisor.review_graph import NODES, build_review_graph, evaluate_with_graph, reusable_search, thread_config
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
    from src.supervisor.review_retry import RetryPolicy

    # 안전장치(rescue)와 재검색 루프(retry)는 둘 중 하나만 생긴다 (루프를 켜면 rescue 대신 돈다)
    nodes = build_review_graph(make_job(), raise_error, unused_judge, supplement=lambda *a: a[2],
                               planner=lambda job: {}).get_graph().nodes
    assert set(NODES) - {"retry"} <= set(nodes) and "retry" not in nodes
    looped = build_review_graph(make_job(), raise_error, unused_judge, supplement=lambda *a: a[2],
                                planner=lambda job: {}, search_with=lambda s: raise_error,
                                retry=RetryPolicy()).get_graph().nodes
    assert set(NODES) - {"rescue"} <= set(looped) and "rescue" not in looped
    plain = build_review_graph(make_job(), raise_error, unused_judge).get_graph().nodes
    assert not {"plan", "rescue", "supplement"} & set(plain)  # 옵션을 안 주면 예전 그래프 그대로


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
                   lambda request: recorded().model_copy(update={"asOfDate": request["asOfDate"]}), **options)
    return saved[0]


def test_run_one_with_graph_switch_gives_same_completion():
    graph = _run_one_completion(use_graph=True)
    assert graph["runStatus"] == "SUCCEEDED"
    assert graph == _run_one_completion(use_graph=False)


def test_passed_deadline_stops_before_any_step():
    completion = evaluate_with_graph(make_job(), raise_error, unused_judge, AS_OF, deadline=time.monotonic() - 1)
    assert completion is None  # 완료 통지 없이 멈춘다


def test_deadline_during_search_keeps_payload_and_retry_reuses_it(monkeypatch):
    from src.supervisor import review_graph

    saver, stopped, retry = InMemorySaver(), make_job(), make_job(runId="run_ret_002")
    clock = {"now": 0.0}
    monkeypatch.setattr(review_graph, "time", SimpleNamespace(monotonic=lambda: clock["now"]))

    def search_then_late(request):
        clock["now"] = 100.0  # 검색하는 동안 시간 제한(50)이 지남
        return recorded()

    assert evaluate_with_graph(stopped, search_then_late, unused_judge, AS_OF, checkpointer=saver,
                               deadline=50.0) is None
    saved = saver.get_tuple(thread_config(stopped)).checkpoint["channel_values"]
    assert "payload" in saved and "completion" not in saved

    clock["now"] = 0.0
    expected = evaluate_with_graph(retry, lambda request: recorded(), law_judge, AS_OF)
    reused = evaluate_with_graph(retry, lambda request: pytest.fail("검색하면 안 됩니다."), law_judge, AS_OF,
                                 checkpointer=saver, previous_run_id=stopped.run_id,
                                 active_index_version=recorded().indexVersion)
    assert reused == expected


def test_retry_does_not_reuse_search_from_another_day():
    saver, first, retry = InMemorySaver(), make_job(), make_job(runId="run_ret_002")
    evaluate_with_graph(first, lambda request: recorded(), law_judge, AS_OF, checkpointer=saver)
    calls = []

    def search(request):
        calls.append(request["asOfDate"])
        return recorded()

    evaluate_with_graph(retry, search, law_judge, date(2026, 12, 2), checkpointer=saver,
                        previous_run_id=first.run_id, active_index_version=recorded().indexVersion)
    assert calls == ["2026-12-02"]


def test_reused_search_skips_supplement():
    saver, first, retry = InMemorySaver(), make_job(), make_job(runId="run_ret_002")
    evaluate_with_graph(first, lambda request: recorded(), law_judge, AS_OF, checkpointer=saver)

    def supplement(job, request, payload):
        pytest.fail("이어 쓴 검색 결과에는 보완 검색을 다시 하지 않는다")

    completion = evaluate_with_graph(retry, raise_error, law_judge, AS_OF, supplement=supplement, checkpointer=saver,
                                     previous_run_id=first.run_id, active_index_version=recorded().indexVersion)
    assert completion["runStatus"] == "SUCCEEDED"


class _TimedStore:
    def __init__(self, job, elapsed, previous=None):
        self.job, self.elapsed, self.previous, self.completed = job, elapsed, previous, []

    def pending_completion(self, run_id):
        return None

    def claim_review(self, run_id):
        return self.job

    def elapsed_seconds(self, run_id):
        return self.elapsed

    def previous_attempt(self, job):
        return self.previous

    def mark_completed(self, run_id, status, completion):
        self.completed.append((status, completion))
        return True

    def mark_delivered(self, run_id):
        pass


def test_run_one_skips_job_past_backend_time_limit_without_notifying():
    from src.supervisor.review_worker import EXPIRED, run_one

    store = _TimedStore(make_job(), elapsed=175)
    assert run_one(store, "run_ret_001", None, unused_judge, lambda run_id, payload: pytest.fail("통지하면 안 됩니다."),
                   lambda request: pytest.fail("검색하면 안 됩니다."), run_timeout=170, use_graph=True) == EXPIRED
    assert store.completed == [("FAILED", None)]


def test_run_one_passes_previous_attempt_to_graph_and_reuses_search():
    from src.supervisor.review_worker import run_one

    saver, first = InMemorySaver(), make_job()
    evaluate_with_graph(first, lambda request: recorded().model_copy(update={"asOfDate": request["asOfDate"]}),
                        law_judge, checkpointer=saver)
    retry = make_job(runId="run_ret_002")
    store, sent = _TimedStore(retry, elapsed=1, previous=first.run_id), []
    assert run_one(store, retry.run_id, None, law_judge, lambda run_id, payload: sent.append(payload),
                   lambda request: pytest.fail("검색하면 안 됩니다."), use_graph=True, checkpointer=saver,
                   run_timeout=170, active_index_version=recorded().indexVersion)
    assert sent and sent[0]["runStatus"] == "SUCCEEDED"


def _traced_search(request, on_progress=None):
    """검색하면서 화면 경로용 진행 기록을 남기는 검색기."""
    if on_progress is not None:
        on_progress(make_event("QUERY_EXPANDED", data={"queries": ["면역력"]}))
        on_progress(make_event("LEGAL_TRACE", kind="graph_path", data={"paths": [{"targetChunkId": "law:8"}]}))
    return recorded()


def test_retry_replays_saved_search_events_so_screen_shows_same_path():
    saver, first, retry = InMemorySaver(), make_job(), make_job(runId="run_ret_002")
    first_events, retry_events = [], []
    evaluate_with_graph(first, _traced_search, law_judge, AS_OF, on_progress=_Callable(first_events),
                        checkpointer=saver)
    assert [e["step"] for e in saver.get_tuple(thread_config(first)).checkpoint["channel_values"]["search_events"]] \
        == ["QUERY_EXPANDED", "LEGAL_TRACE"]

    completion = evaluate_with_graph(retry, lambda request, on_progress=None: pytest.fail("검색하면 안 됩니다."),
                                     law_judge, AS_OF, on_progress=_Callable(retry_events), checkpointer=saver,
                                     previous_run_id=first.run_id, active_index_version=recorded().indexVersion)
    assert completion["runStatus"] == "SUCCEEDED"
    assert [e["step"] for e in retry_events] == [e["step"] for e in first_events] == \
        ["QUERY_EXPANDED", "LEGAL_TRACE", "JUDGING", "JUDGED"]
    assert [(e.get("kind"), e.get("data")) for e in retry_events[:2]] == \
        [(e.get("kind"), e.get("data")) for e in first_events[:2]]
    assert all("seq" not in e for e in retry_events[:2])  # 순번은 이번 실행의 통로가 새로 붙인다

    # 재시도의 재시도도 같은 기록을 이어받는다
    again = []
    evaluate_with_graph(make_job(runId="run_ret_003"), raise_error, law_judge, AS_OF, on_progress=_Callable(again),
                        checkpointer=saver, previous_run_id=retry.run_id, active_index_version=recorded().indexVersion)
    assert [e["step"] for e in again][:2] == ["QUERY_EXPANDED", "LEGAL_TRACE"]


def test_retry_from_old_checkpoint_without_events_still_reuses_search():
    saver, first, retry = InMemorySaver(), make_job(), make_job(runId="run_ret_002")
    graph = build_review_graph(first, lambda request: recorded(), law_judge, checkpointer=saver)
    graph.invoke({"as_of": AS_OF.isoformat()}, thread_config(first))  # 진행 기록 통로 없이 돈 실행
    events = []
    completion = evaluate_with_graph(retry, raise_error, law_judge, AS_OF, on_progress=_Callable(events),
                                     checkpointer=saver, previous_run_id=first.run_id,
                                     active_index_version=recorded().indexVersion)
    assert completion["runStatus"] == "SUCCEEDED"
    assert [e["step"] for e in events] == ["JUDGING", "JUDGED"]


@pytest.mark.parametrize(("stored", "active", "matches"), [
    ("bm25-v1+dense-a", "bm25-v1+dense-a", True),
    ("bm25-v1+dense-a", "bm25-v1+dense-b", False),
    ("dense-a", "bm25-v1+dense-a", False),
    (None, "bm25-v1+dense-a", False),
    ("bm25-v1+dense-a", None, False),
])
def test_reusable_search_requires_active_response_index_version(stored, active, matches):
    payload = {"status": "FOUND"}
    if stored is not None:
        payload["indexVersion"] = stored
    saved = SimpleNamespace(checkpoint={"channel_values": {"as_of": AS_OF.isoformat(), "payload": payload}})
    saver = SimpleNamespace(get_tuple=lambda config: saved)
    assert (reusable_search(saver, "previous", AS_OF, active) is not None) == matches


def test_same_day_retry_searches_again_after_index_switch():
    saver, first, retry = InMemorySaver(), make_job(), make_job(runId="run_ret_002")
    evaluate_with_graph(first, lambda request: recorded(), law_judge, AS_OF, checkpointer=saver)
    active = recorded().indexVersion + "-new"

    def search(request):
        return recorded().model_copy(update={"indexVersion": active})

    completion = evaluate_with_graph(retry, search, law_judge, AS_OF, checkpointer=saver,
                                     previous_run_id=first.run_id, active_index_version=active)
    assert completion["runStatus"] == "SUCCEEDED"
    state = saver.get_tuple(thread_config(retry)).checkpoint["channel_values"]
    assert state["payload"]["indexVersion"] == active
    assert "reused_from" not in state


@pytest.mark.parametrize(("changed", "matches"), [
    ({}, True),
    ({"asOfDate": "2026-11-30"}, False),
    ({"datePolicy": "ALL"}, False),
    ({"asOfDate": None}, False),
])
def test_reusable_search_drops_payload_with_other_date_policy_without_raising(changed, matches):
    request = retrieval_request(make_job(), AS_OF)
    payload = recorded().model_dump(mode="json", by_alias=True) | {"asOfDate": request["asOfDate"],
                                                                 "datePolicy": request["datePolicy"]} | changed
    values = {"as_of": AS_OF.isoformat(), "request": request, "payload": payload}
    saver = SimpleNamespace(get_tuple=lambda config: SimpleNamespace(checkpoint={"channel_values": values}))
    found = reusable_search(saver, "previous", AS_OF, payload["indexVersion"], request)
    assert (found is not None) == matches
