"""단계별 시간 기록: 시간과 실행 번호만 보내고, 실패해도 심의에 영향을 주지 않는다."""
import pytest

from src.supervisor import step_timing
from src.supervisor.step_timing import StepTimer


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://127.0.0.1:9")


def test_nested_steps_and_error_type_only(keys):
    timer = StepTimer("run-1", "worker:per-job")
    judge = timer.wrap("판정 모델 호출", lambda text: 1 / 0)
    with pytest.raises(ZeroDivisionError), timer.step("심의 실행"):
        judge("비밀 광고 문구")
    assert [(s["name"], s["parent"], s["error"]) for s in timer.steps] == [
        ("심의 실행", None, "ZeroDivisionError"), ("판정 모델 호출", 0, "ZeroDivisionError")]
    assert "비밀" not in str(timer.steps)


def test_does_nothing_without_keys(monkeypatch):
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    timer = StepTimer("run-1", "worker:per-job")
    assert timer.wrap("근거 검색", len) is len
    with timer.step("a"):
        pass
    timer.finish(lambda run_id: pytest.fail("키가 없으면 DB도 조회하지 않는다"))


def test_send_failure_never_escapes(keys, monkeypatch):
    timer = StepTimer("run-1", "worker:per-job")
    with timer.step("a"):
        pass
    monkeypatch.setattr(timer, "_send", lambda *a: 1 / 0)
    timer.finish(lambda run_id: 3.0)


def test_exported_spans_keep_real_times_and_parents(keys):
    exporting = pytest.importorskip("opentelemetry.sdk.trace.export.in_memory_span_exporter")
    pytest.importorskip("langfuse")
    exporter = exporting.InMemorySpanExporter()
    timer = StepTimer("run-1", "worker:per-job")
    timer.stage = "AI_SCREENING"
    with timer.step("심의 실행"), timer.step("근거 검색"):
        pass
    accepted = timer.started - 5_000_000_000
    timer._send(accepted, timer.steps[0]["end"] + 1, exporter=exporter)
    spans = {s.name: s for s in exporter.get_finished_spans()}
    root = spans["심의 전체 (접수→완료 통지)"]
    assert root.start_time == accepted and root.parent is None
    assert spans["워커 시작 대기"].end_time == timer.started
    assert spans["근거 검색"].parent.span_id == spans["심의 실행"].context.span_id
    assert spans["근거 검색"].start_time == timer.steps[1]["start"]
    from langfuse import Langfuse
    assert f"{root.context.trace_id:032x}" == Langfuse.create_trace_id(seed="run-1")


def test_model_tokens_go_to_the_open_step_as_generation(keys):
    """토큰 수는 그 호출을 감싼 단계에만 붙고, 캐시된 입력은 input에서 빠져 따로 적힌다."""
    exporting = pytest.importorskip("opentelemetry.sdk.trace.export.in_memory_span_exporter")
    pytest.importorskip("langfuse")
    import json
    step_timing.record_usage("gpt-5.6-luna", {"prompt_tokens": 1})  # 열린 단계가 없으면 버린다
    timer = StepTimer("run-1", "worker:per-job")
    usage = {"prompt_tokens": 100, "completion_tokens": 20, "prompt_tokens_details": {"cached_tokens": 30}}
    with timer.step("심의 실행"):
        with timer.step("판정 모델 호출"):
            step_timing.record_usage("gpt-5.6-luna", usage)
            step_timing.record_usage("gpt-5.6-luna", usage)  # 다시 물어본 호출도 더한다
        step_timing.record_usage("gpt-5.6-luna", None)
    assert timer.steps[0]["usage"] == {}
    assert timer.steps[1]["usage"] == {"input": 140, "input_cached_tokens": 60, "output": 40}
    exporter = exporting.InMemorySpanExporter()
    timer._send(timer.started, timer.steps[0]["end"] + 1, exporter=exporter)
    spans = {s.name: s for s in exporter.get_finished_spans()}
    model_call = spans["판정 모델 호출"].attributes
    assert model_call["langfuse.observation.type"] == "generation"
    assert model_call["langfuse.observation.model.name"] == "gpt-5.6-luna"
    assert json.loads(model_call["langfuse.observation.usage_details"])["output"] == 40
    assert "langfuse.observation.type" not in spans["심의 실행"].attributes


def test_enabled_switch(keys, monkeypatch):
    assert step_timing.enabled()
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
    assert not step_timing.enabled()


def test_consecutive_jobs_in_one_process_are_all_sent_over_http(keys, monkeypatch):
    """워커가 계속 떠 있어도 두 번째 심의부터 기록이 사라지지 않는다. 다른 기능의 Langfuse 클라이언트도 건드리지 않는다."""
    trace_exporter = pytest.importorskip("opentelemetry.exporter.otlp.proto.http.trace_exporter")
    langfuse = pytest.importorskip("langfuse")
    sent = []

    class Exporter:
        def __init__(self, endpoint, headers, timeout):
            assert endpoint == "http://127.0.0.1:9/api/public/otel/v1/traces"
            assert headers["Authorization"].startswith("Basic ")

        def export(self, spans):
            sent.extend(span.attributes["langfuse.trace.metadata.runId"] for span in spans)

        def shutdown(self):
            pass

    monkeypatch.setattr(trace_exporter, "OTLPSpanExporter", Exporter)
    monkeypatch.setattr(langfuse.Langfuse, "__init__", lambda *a, **k: pytest.fail("클라이언트를 만들지 않는다"))
    for run_id in ("run-1", "run-2"):
        timer = StepTimer(run_id, "worker:resident")
        with timer.step("a"):
            pass
        timer.finish(lambda run_id: 1.0)
    assert sent.count("run-1") == sent.count("run-2") == 3


def _send_one(monkeypatch, developer):
    exporting = pytest.importorskip("opentelemetry.sdk.trace.export.in_memory_span_exporter")
    pytest.importorskip("langfuse")
    if developer is None:
        monkeypatch.delenv("LANGFUSE_DEVELOPER", raising=False)
    else:
        monkeypatch.setenv("LANGFUSE_DEVELOPER", developer)
    exporter = exporting.InMemorySpanExporter()
    timer = StepTimer("run-1", "worker:resident")
    with timer.step("a"):
        pass
    timer._send(timer.started, timer.steps[0]["end"], exporter=exporter)
    return exporter.get_finished_spans()


def test_developer_name_is_tagged(keys, monkeypatch):
    for span in _send_one(monkeypatch, " tester "):
        assert list(span.attributes["langfuse.trace.tags"]) == ["worker:resident", "developer:tester"]
        assert span.attributes["langfuse.trace.metadata.developer"] == "tester"


def test_no_developer_name_keeps_old_attributes(keys, monkeypatch):
    for span in _send_one(monkeypatch, None):
        assert list(span.attributes["langfuse.trace.tags"]) == ["worker:resident"]
        assert "langfuse.trace.metadata.developer" not in span.attributes


def test_step_summary_is_attached_to_its_span(keys):
    exporting = pytest.importorskip("opentelemetry.sdk.trace.export.in_memory_span_exporter")
    pytest.importorskip("langfuse")
    exporter = exporting.InMemorySpanExporter()
    timer = StepTimer("run-1", "worker:per-job")
    search = timer.wrap("근거 검색", lambda text: ["a", "b"], lambda result, text: {"evidenceCount": len(result), "x": None})
    with timer.step("심의 실행"):
        assert search("비밀 광고 문구") == ["a", "b"]
    timer._send(timer.started, timer.steps[0]["end"] + 1, exporter=exporter)
    spans = {s.name: s for s in exporter.get_finished_spans()}
    attributes = spans["근거 검색"].attributes
    assert attributes["langfuse.observation.metadata.evidenceCount"] == "2"
    assert "langfuse.observation.metadata.x" not in attributes  # 값이 없으면 보내지 않는다
    assert not any(key.startswith("langfuse.observation.metadata.") for key in spans["심의 실행"].attributes)
    assert "비밀" not in str(timer.steps)


def test_summary_failure_keeps_result(keys):
    timer = StepTimer("run-1", "worker:per-job")
    judge = timer.wrap("판정 모델 호출", lambda text: "결과", lambda result, text: 1 / 0)
    assert judge("문구") == "결과"
    assert timer.steps[0]["summary"] == {} and timer.steps[0]["error"] is None
