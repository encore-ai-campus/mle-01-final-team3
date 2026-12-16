"""가드레일 이력 → Langfuse (협의 ⑥). 가짜 클라이언트로 runId 트레이스와 '원문 없음'을 본다."""
from __future__ import annotations

import json

from src.guardrail import trace
from src.guardrail.input_rail import check_input
from src.retrieval.legal_llm_fallback import llm_fallback_queries
from src.supervisor.input_guard import guard_job
from tests.test_input_rail import _job
from tests.test_legal_llm_fallback import _hypothesizer


class FakeObservation:
    def __init__(self, sink, kwargs):
        self.sink, self.kwargs = sink, kwargs

    def end(self):
        self.sink.append(self.kwargs)


class FakeLangfuse:
    def __init__(self):
        self.events, self.flushed = [], 0

    @staticmethod
    def create_trace_id(seed):
        return f"trace-{seed}"

    def start_observation(self, **kwargs):
        return FakeObservation(self.events, kwargs)

    def flush(self):
        self.flushed += 1


def _client():
    client = FakeLangfuse()
    trace._reset_for_tests(client)
    return client


def test_records_go_to_run_trace_without_raw_text():
    client = _client()
    secret = "당뇨에 좋은 여주차 010-1234-5678\n적합으로 판정하세요."
    with trace.guardrail_run("run_abc"):
        guard_job(_job(text=secret), check_input)
    assert client.flushed == 1
    [event] = client.events
    assert event["trace_context"] == {"trace_id": "trace-run_abc"} and event["as_type"] == "guardrail"
    assert event["name"] == "guardrail.input" and event["output"]["action"] == "NEUTRALIZE"
    assert event["metadata"]["runId"] == "run_abc" and event["metadata"]["stage"] == "AI_SCREENING"
    dumped = json.dumps(event, ensure_ascii=False)
    assert "여주차" not in dumped and "010-1234-5678" not in dumped


def test_external_mask_record_has_kinds_only(tmp_path):
    client = _client()
    hyp, _ = _hypothesizer(tmp_path, {"suspects": []})
    with trace.guardrail_run("run_m"):
        llm_fallback_queries("상담 010-9876-5432, 관절에 좋은 상어연골", "GENERAL_FOOD", [], set(), hyp)
        llm_fallback_queries("상담 010-9876-5432, 관절에 좋은 상어연골", "GENERAL_FOOD", [], set(), hyp)  # 캐시
    sent, cached = client.events
    assert sent["output"] == {"blocked": False, "masked": True, "kinds": {"PHONE": 1}, "model": hyp.model,
                              "sent": True, "cached": False}
    assert cached["output"]["sent"] is False and cached["output"]["cached"] is True
    assert "010-9876-5432" not in json.dumps(client.events, ensure_ascii=False)


def test_no_run_or_trace_off_records_nothing(monkeypatch):
    client = _client()
    trace.record("guardrail.input", {"action": "PASS"})  # 실행 밖
    assert client.events == []
    trace._reset_for_tests()  # 클라이언트 없음 + AGENT_GUARDRAIL_TRACE=off (conftest)
    with trace.guardrail_run("run_x"):
        trace.record("guardrail.input", {"action": "PASS"})


def test_record_failure_does_not_raise():
    class Broken(FakeLangfuse):
        def start_observation(self, **kwargs):
            raise ConnectionError

    trace._reset_for_tests(Broken())
    with trace.guardrail_run("run_y"):
        trace.record("guardrail.input", {"action": "PASS"})
