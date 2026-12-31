"""실시간 경로 추적 진행 기록: 검색기가 계약 필드대로 내보내고, 기록 오류가 검색·심의를 멈추지 않는지."""
import json
import re
import threading
from datetime import date
from types import SimpleNamespace

import httpx

from src.retrieval.candidate_audit import CandidateAuditCollector
from src.retrieval.progress import (
    AUDIT_REASONS, MAX_CANDIDATES, MAX_DATA_BYTES, REASONS, RELATIONS, STATUSES, STEPS, TRACE_KINDS,
    ProgressReporter, data_size, fit_data, make_event,
)
from src.supervisor.progress_sink import ProgressSink
from test_evidence_contract import adapter, request  # noqa: F401
from test_graph_expansion import FakeGraph

ISO_MS = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}\+09:00$")


def check_contract(event: dict) -> None:
    """md 계약서 '기록 1건' 표: step·status·occurredAt 필수, kind는 LEGAL_TRACE만, data 16KB 이하."""
    assert set(event) <= {"step", "kind", "status", "occurredAt", "data"}, event
    assert event["step"] in STEPS and event["status"] in STATUSES
    assert ISO_MS.match(event["occurredAt"]), event["occurredAt"]
    assert ("kind" in event) == (event["step"] == "LEGAL_TRACE")
    data = event.get("data") or {}
    assert data_size(data) <= MAX_DATA_BYTES
    if event["step"] in ("CANDIDATES_FOUND", "EVIDENCE_SELECTED") and event["status"] == "DONE":
        items = data["candidates" if event["step"] == "CANDIDATES_FOUND" else "selected"]
        assert len(items) <= MAX_CANDIDATES
        for item in items:
            assert set(item) <= {"chunkId", "kind", "label", "score", "rule"} and item["chunkId"]
            assert item["kind"] in ("LAW", "CASE", "FACT")
    if event["step"] == "QUERY_EXPANDED":
        assert all(set(q) == {"rule", "text"} for q in data["queries"])
    if event["step"] == "LEGAL_TRACE":
        kind = event["kind"]
        assert kind in TRACE_KINDS
        if kind in ("DROPPED", "SELECTED"):
            assert set(data) <= {"node", "reason", "detail"} and data["reason"] in REASONS
            assert len(data.get("detail", "")) <= 100
        if kind == "HOP":
            assert set(data) == {"from", "relation", "to"} and data["relation"] in RELATIONS
            assert data["from"]["chunkId"] and data["to"]["chunkId"]
        for node in [data.get("node"), data.get("from"), data.get("to")]:
            if node is not None:
                assert set(node) <= {"chunkId", "label", "title"} and node["chunkId"]


# ---------- 검색기 ----------

def test_search_emits_contract_events_in_order_without_changing_results(adapter):
    service, out, _, _ = adapter
    plain = service.search_evidence(request(out.name))
    events = []
    traced = service.search_evidence(request(out.name), on_progress=events.append)
    assert traced.model_dump(exclude={"candidateAudit"}) == plain.model_dump(exclude={"candidateAudit"})
    for event in events:
        check_contract(event)
    steps = [e["step"] for e in events]
    assert steps[0] == "QUERY_EXPANDED" and steps[-1] == "EVIDENCE_SELECTED"
    assert steps.count("CANDIDATES_FOUND") == 2  # 법령·사례
    found = [e for e in events if e["step"] == "CANDIDATES_FOUND"]
    assert [e["data"]["target"] for e in found] == ["LAW", "CASE"]
    assert found[0]["data"]["candidates"][0]["rule"] == "original"
    selected = [e["data"]["node"]["chunkId"] for e in events if e.get("kind") == "SELECTED"]
    assert selected == [r.chunkId for r in plain.results]
    assert [s["chunkId"] for s in events[-1]["data"]["selected"]] == [r.chunkId for r in plain.results]
    law_node = next(e["data"]["node"] for e in events if e.get("kind") == "SELECTED")
    assert law_node["label"] == "제8조"  # 화면 표시용 짧은 이름 (조항 위치)


def test_graph_pair_emits_hop_and_dropped_with_reason_codes(adapter):
    service, out, _, _ = adapter
    service.graph = FakeGraph()
    req = request(out.name, ["LEGAL_PROVISION"])
    req["datePolicy"], req["topK"] = "FUTURE_PRECHECK", {"LEGAL_PROVISION": 1}
    events = []
    result = service.search_evidence(req, on_progress=events.append)
    for event in events:
        check_contract(event)
    hops = [e["data"] for e in events if e.get("kind") == "HOP"]
    assert hops == [{"from": hops[0]["from"], "relation": "DEFINED_BY", "to": hops[0]["to"]}]
    assert (hops[0]["from"]["chunkId"], hops[0]["to"]["chunkId"]) == ("z:1", "next:1")
    reasons = {e["data"]["node"]["chunkId"]: e["data"]["reason"] for e in events if e.get("kind") == "DROPPED"}
    assert reasons["old:1"] == "NOT_IN_FORCE" and reasons["book:1"] == "OUT_OF_SCOPE"
    assert reasons["missing:1"] == "SOURCE_UNVERIFIABLE"
    dropped = next(e["data"] for e in events if e.get("kind") == "DROPPED" and e["data"]["node"]["chunkId"] == "old:1")
    assert dropped["detail"].endswith("에서 그래프로 연결된 후보")
    picked = {e["data"]["node"]["chunkId"]: e["data"]["reason"] for e in events if e.get("kind") == "SELECTED"}
    assert picked == {"z:1": "BEST_MATCH", "next:1": "GRAPH_LINKED"}
    assert [r.chunkId for r in result.results] == ["z:1", "next:1"]
    # next:1은 검색 단계에서 먼저 보였다가 topK 1이라 빠지고(DROPPED NOT_RETAINED), 그래프로 다시 붙는다(HOP).
    assert reasons["next:1"] == "NOT_RETAINED"
    # 그래프 조회 순서: 출발 조항 LOOKING → 연결 후보 EXAMINING → HOP 또는 DROPPED
    trace = [(e["kind"], e["data"].get("node", e["data"].get("to", {})).get("chunkId")) for e in events
             if e["step"] == "LEGAL_TRACE" and e["kind"] in ("LOOKING", "EXAMINING", "HOP", "DROPPED")]
    graph = trace[trace.index(("LOOKING", "z:1")):]
    assert [kind for kind, _ in trace].count("LOOKING") == 1  # 출발 조항당 한 번
    assert ("HOP", "next:1") in graph
    for target in ("next:1", "old:1", "book:1", "missing:1"):
        examined = graph.index(("EXAMINING", target))
        assert any(cid == target and kind in ("HOP", "DROPPED") for kind, cid in graph[examined + 1:])


def test_reference_attachment_emits_references_hop(adapter):
    from src.retrieval.evidence_contract import SearchRequest
    from src.retrieval.graph_expansion import GraphLink
    service, out, _, _ = adapter
    req = request(out.name, ["LEGAL_PROVISION"])
    req["datePolicy"] = "FUTURE_PRECHECK"
    parsed = SearchRequest.model_validate(req)
    bundle = service._bundle(out.name)
    options = dict(k=5, scope="law", as_of_date=parsed.asOfDate, date_policy=parsed.datePolicy)
    # 검색 순위와 상관없이 z:1을 출발 조항으로 고정한다 (FUTURE_PRECHECK에서는 next:1이 1위일 수 있다)
    selected = [h for h in bundle.retriever.search("광고", **options) if h.chunk_id == "z:1"]
    assert len(selected) == 1
    service.graph = SimpleNamespace(referenced_provisions=lambda ids: [GraphLink("z:1", "next:1", "ref")])
    events = []
    attached = service._attach_reference(bundle, parsed, "광고", options, selected,
                                         progress=ProgressReporter(events.append))
    assert [h.chunk_id for h in attached] == ["z:1", "next:1"]
    for event in events:
        check_contract(event)
    assert [(e["kind"], e["data"].get("node", {}).get("chunkId")) for e in events][:2] == [
        ("LOOKING", "z:1"), ("EXAMINING", "next:1")]
    hop = events[-1]["data"]
    assert (hop["from"]["chunkId"], hop["relation"], hop["to"]["chunkId"]) == ("z:1", "REFERENCES", "next:1")


def test_guarded_search_examines_shown_candidates_once_before_deciding(monkeypatch):
    """적용 조건 검사(guarded)를 하는 전략: 검사한 후보마다 EXAMINING 다음에 DROPPED가 온다."""
    from src.retrieval import search_evidence as module
    from src.retrieval.search_evidence import EvidenceSearchService
    from test_search_expansion_scope import hit

    r012 = "426e03491e10c123:B001:R012"
    monkeypatch.setattr(module, "hypothesis_queries", lambda *_: [])

    class Retriever:
        def search(self, _query, **_options):
            return [hit(r012), hit("other")]

    bundle = SimpleNamespace(retriever=Retriever(), encoder_lock=threading.RLock(),
                             judgment_ids=frozenset({r012, "other"}))
    parsed = SimpleNamespace(topK={"LEGAL_PROVISION": 2}, asOfDate="2026-12-03", datePolicy="IN_FORCE",
                             filters={}, requestId="test", claim=SimpleNamespace(text="바삭한 과자"),
                             product=SimpleNamespace(productCategory="GENERAL_FOOD"))
    events = []
    progress = ProgressReporter(events.append)
    audit = CandidateAuditCollector("test", listener=progress.dropped)
    ids = [h.chunk_id for h in EvidenceSearchService(legal_strategy="guarded_v8")._search_target(
        bundle, parsed, "LEGAL_PROVISION", parsed.claim.text, audit=audit, progress=progress)]
    assert r012 not in ids
    for event in events:
        check_contract(event)
    trace = [(e["kind"], e["data"]["node"]["chunkId"]) for e in events if e.get("kind") in ("EXAMINING", "DROPPED")]
    examined = [cid for kind, cid in trace if kind == "EXAMINING"]
    assert sorted(examined) == sorted({r012, "other"})  # 후보당 한 번
    assert trace.index(("EXAMINING", r012)) < trace.index(("DROPPED", r012))
    dropped = next(e["data"] for e in events if e.get("kind") == "DROPPED" and e["data"]["node"]["chunkId"] == r012)
    assert dropped["reason"] == "CONDITION_NOT_MET"


def test_looking_and_examining_share_a_budget():
    from src.retrieval.progress import MAX_MINOR_EVENTS
    events = []
    progress = ProgressReporter(events.append)
    for i in range(MAX_MINOR_EVENTS + 20):
        progress.looking(f"o{i}")
        progress.examining(f"c{i}", graph=True)
    assert len(events) == MAX_MINOR_EVENTS
    progress.examining("not-shown")
    assert len(events) == MAX_MINOR_EVENTS


def test_broken_progress_callback_never_changes_search(adapter):
    service, out, _, _ = adapter
    plain = service.search_evidence(request(out.name))

    def broken(event):
        raise RuntimeError("전송 통로 고장")

    result = service.search_evidence(request(out.name), on_progress=broken)
    assert result.model_dump() == plain.model_dump()


def test_failed_target_is_reported_as_failed_step(adapter):
    service, out, f, _ = adapter
    (f["chunk_path"].parent / f["chunks"][0]["source_path"]).unlink()
    events = []
    response = service.search_evidence(request(out.name), on_progress=events.append)
    assert response.targetStatuses["LEGAL_PROVISION"].status == "FAILED"
    failed = [e for e in events if e["status"] == "FAILED"]
    assert failed[0]["step"] == "CANDIDATES_FOUND" and failed[0]["data"]["target"] == "LAW"
    for event in events:
        check_contract(event)


def test_every_audit_reason_maps_to_a_contract_code():
    from typing import get_args
    from src.retrieval.candidate_audit import RejectionReason
    assert set(get_args(RejectionReason)) == set(AUDIT_REASONS)
    assert set(AUDIT_REASONS.values()) <= set(REASONS)


def test_dropped_only_for_shown_or_graph_candidates_once_each():
    events = []
    progress = ProgressReporter(events.append)
    progress.shown = {"a"}
    audit = CandidateAuditCollector("r", listener=progress.dropped)
    audit.record("a", "LEGAL_PROVISION", "LEGAL_GUARD", "R012_CONDITION_NOT_MET")
    audit.record("a", "LEGAL_PROVISION", "FINAL_SELECTION", "SELECTION_NOT_RETAINED")  # 같은 후보 두 번째 → 안 보냄
    audit.record("hidden", "LEGAL_PROVISION", "NARROWING", "JUDGMENT_NARROWING", source="judgment")
    audit.record("g", "LEGAL_PROVISION", "GRAPH_EXPANSION", "DUPLICATE", source="graph", origin="a")
    assert [(e["data"]["node"]["chunkId"], e["data"]["reason"]) for e in events] == [
        ("a", "CONDITION_NOT_MET"), ("g", "DUPLICATE")]
    assert audit.finish(set()).totalRejected == 4  # 보고서용 탈락 기록은 그대로


def test_listener_error_keeps_audit_record():
    def broken(event):
        raise RuntimeError("x")
    audit = CandidateAuditCollector("r", listener=broken)
    audit.record("a", "LEGAL_PROVISION", "LEGAL_GUARD", "PRODUCT_CONFLICT")
    assert audit.finish(set()).totalRejected == 1


def test_oversized_data_is_trimmed_or_skipped():
    big = {"candidates": [{"chunkId": f"c{i}", "label": "x" * 200} for i in range(200)]}
    fitted = fit_data(big)
    assert data_size(fitted) <= MAX_DATA_BYTES and 0 < len(fitted["candidates"]) < 200
    assert fit_data({"detail": "x" * (MAX_DATA_BYTES + 1)}) is None
    events = []
    ProgressReporter(events.append).emit("LEGAL_TRACE", kind="LOOKING", data={"node": {"chunkId": "x" * 20000}})
    assert events == []


def test_no_callback_means_no_work():
    progress = ProgressReporter(None)
    assert not progress.enabled
    progress.found("LEGAL_PROVISION", "m", [SimpleNamespace(chunk_id="a", score=1.0)])
    assert progress.shown == set()


# ---------- 워커 ----------

def test_sink_numbers_in_order_caps_at_limit_and_flushes_on_close():
    sent, lock = [], threading.Lock()

    def send(run_id, events):
        with lock:
            sent.extend((run_id, e["seq"]) for e in events)

    sink = ProgressSink("run-1", send, limit=5)
    for _ in range(7):
        sink.emit("LEGAL_TRACE", kind="EXAMINING", data={"node": {"chunkId": "a"}})
    sink.close()
    assert sent == [("run-1", n) for n in range(1, 6)] and sink.over_limit == 2


def test_sink_retries_then_continues_and_stops_on_unknown_endpoint():
    calls = []

    def flaky(run_id, events):
        calls.append([e["seq"] for e in events])
        raise httpx.ConnectError("down")

    sink = ProgressSink("run-1", flaky, retry_delay=0)
    sink.emit("ACCEPTED")
    sink.close()
    assert calls == [[1], [1]] and sink.failed == 1  # 한 번 더 보내 보고 버린다

    def missing(run_id, events):
        calls.append("404")
        response = httpx.Response(404, request=httpx.Request("POST", "http://x"))
        raise httpx.HTTPStatusError("404", request=response.request, response=response)

    calls.clear()
    sink = ProgressSink("run-2", missing, retry_delay=0)
    sink.emit("ACCEPTED")
    sink.close()
    sink.emit("JUDGING", "STARTED")  # 꺼진 뒤에는 받지도 않는다
    assert calls == ["404"]


def test_evaluate_with_search_passes_callback_and_emits_judging():
    from src.supervisor import retrieval_evidence
    from test_agent_retrieval_evidence import law_judge, make_job, ADAPTER_RECORD
    from src.retrieval.evidence_contract import SearchResult

    recorded = SearchResult.model_validate(json.loads(ADAPTER_RECORD.read_text(encoding="utf-8"))["response"])
    received = []

    def search(request, on_progress=None):
        received.append(on_progress)
        on_progress(make_event("QUERY_EXPANDED", data={"queries": []}))
        return recorded

    events = []
    sink = SimpleNamespace(emit=lambda step, status="DONE", **kw: events.append(make_event(step, status, **kw)))
    callback = _Callable(events, sink)
    completion = retrieval_evidence.evaluate_with_search(make_job(), search, law_judge, date(2026, 12, 1),
                                                         on_progress=callback)
    assert completion["runStatus"] == "SUCCEEDED" and received == [callback]
    assert [e["step"] for e in events] == ["QUERY_EXPANDED", "JUDGING", "JUDGED"]
    judged = events[-1]
    assert judged["status"] == "DONE"
    assert judged["data"] == {"decision": "UNSUITABLE", "violationCode": "3",
                              "citedIds": ["7d237411cc7cb62e:A008:P001:I003"]}
    for event in events:
        check_contract(event)


class _Callable:
    """ProgressSink처럼 호출(on_progress)과 emit을 모두 받는 테스트용 통로."""

    def __init__(self, events, sink):
        self.events, self.emit = events, sink.emit

    def __call__(self, event):
        self.events.append(event)


def test_search_failure_marks_judged_skipped_and_broken_emit_keeps_result():
    from src.supervisor import retrieval_evidence
    from test_agent_retrieval_evidence import make_job, unused_judge, law_judge, ADAPTER_RECORD
    from src.retrieval.evidence_contract import SearchResult

    events = []
    callback = _Callable(events, SimpleNamespace(emit=lambda step, status="DONE", **kw: events.append(
        make_event(step, status, **kw))))

    def failing(request, on_progress=None):
        raise RuntimeError("색인 없음")

    completion = retrieval_evidence.evaluate_with_search(make_job(), failing, unused_judge, date(2026, 12, 1),
                                                         on_progress=callback)
    assert completion["error"]["code"] == "SEARCH_FAILED"
    assert events[-1]["step"] == "JUDGED" and events[-1]["status"] == "SKIPPED"
    assert events[-1]["data"] == {"errorCode": "SEARCH_FAILED"}

    recorded = SearchResult.model_validate(json.loads(ADAPTER_RECORD.read_text(encoding="utf-8"))["response"])

    def broken_emit(*a, **kw):
        raise RuntimeError("통로 고장")

    broken = _Callable([], SimpleNamespace(emit=broken_emit))
    completion = retrieval_evidence.evaluate_with_search(make_job(), lambda r, on_progress=None: recorded,
                                                         law_judge, date(2026, 12, 1), on_progress=broken)
    assert completion["runStatus"] == "SUCCEEDED"


def test_run_one_sends_accepted_first_and_closes_before_notify():
    from src.supervisor.review_worker import run_one
    from test_agent_retrieval_evidence import make_job, law_judge, ADAPTER_RECORD
    from src.retrieval.evidence_contract import SearchResult

    recorded = SearchResult.model_validate(json.loads(ADAPTER_RECORD.read_text(encoding="utf-8"))["response"])
    job = make_job()
    order = []

    class Store:
        def pending_completion(self, run_id):
            return None

        def claim_review(self, run_id):
            return job

        def mark_completed(self, run_id, status, completion):
            return True

        def mark_delivered(self, run_id):
            order.append("delivered")

    sent = []

    def send(run_id, events):
        sent.extend(events)

    sinks = []

    def progress(run_id):
        sinks.append(ProgressSink(run_id, send))
        return sinks[-1]

    def notify(run_id, payload):
        order.append(("notify", [e["step"] for e in sent]))

    def search(request, on_progress=None):
        on_progress(make_event("QUERY_EXPANDED", data={"queries": []}))
        return recorded.model_copy(update={"asOfDate": request["asOfDate"]})

    assert run_one(Store(), job.run_id, None, law_judge, notify, search, progress=progress)
    assert order[0] == ("notify", ["ACCEPTED", "QUERY_EXPANDED", "JUDGING", "JUDGED"])
    assert [e["seq"] for e in sent] == [1, 2, 3, 4]
    for event in sent:
        check_contract({k: v for k, v in event.items() if k != "seq"})


def test_run_one_without_progress_is_unchanged():
    from src.supervisor.review_worker import run_one
    from test_agent_retrieval_evidence import make_job, law_judge, ADAPTER_RECORD
    from src.retrieval.evidence_contract import SearchResult

    recorded = SearchResult.model_validate(json.loads(ADAPTER_RECORD.read_text(encoding="utf-8"))["response"])
    job = make_job()
    store = SimpleNamespace(pending_completion=lambda r: None, claim_review=lambda r: job,
                            mark_completed=lambda *a: True, mark_delivered=lambda r: None)
    payloads = []
    assert run_one(store, job.run_id, None, law_judge, lambda r, p: payloads.append(p),
                   lambda request: recorded.model_copy(update={"asOfDate": request["asOfDate"]}))
    assert payloads[0]["runStatus"] == "SUCCEEDED"

