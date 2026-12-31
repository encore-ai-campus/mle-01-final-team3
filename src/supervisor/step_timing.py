"""심의 한 건의 단계별 걸린 시간을 재서 Langfuse로 보낸다 (기획보고서 FR-013의 첫 단계).

- 보내는 것: runId, 작업 단계(stage), 단계 이름·시작·끝 시각, 오류 종류 이름, 입력 가드레일 처리·규칙 이름(annotate),
  단계별 결과 요약(wrap의 summarize: 근거 개수·판정·위반 코드·실패 코드 같은 짧은 값, 2026-12-22),
  모델 호출 단계의 모델 이름·토큰 수(record_usage). 광고 문구·검색 원문·판정 이유 문장은 보내지 않는다
- 비용: 토큰 수가 붙은 단계는 generation으로 보낸다. Langfuse가 모델 단가표로 비용을 계산한다
- 심의 중에는 시간을 메모리에만 적고, 완료 통지까지 끝난 뒤 한꺼번에 보낸다. Langfuse가 느리거나 멈춰도 심의는 그대로다
- 켜기: .env에 LANGFUSE_PUBLIC_KEY·LANGFUSE_SECRET_KEY·LANGFUSE_BASE_URL. 키가 없으면 보내지 않는다
- 잠시 끄기: LANGFUSE_TRACING_ENABLED=false
- 누가 보냈는지: LANGFUSE_DEVELOPER=본인이름. 태그 developer:이름과 metadata developer로 붙는다. 비우면 붙이지 않는다
- trace ID는 runId로 만들어 같은 실행을 서비스 기록과 맞춰 볼 수 있다
"""
import base64
import contextvars
import functools
import json
import logging
import os
import time
from contextlib import contextmanager

logger = logging.getLogger(__name__)
SEND_TIMEOUT_SECONDS = 5
_open_step: contextvars.ContextVar[dict | None] = contextvars.ContextVar("open_step", default=None)


def record_usage(model: str, usage) -> None:
    """OpenAI 답의 usage(토큰 수)를 지금 열린 단계에 더한다. 열린 단계가 없거나 usage가 없으면 아무것도 안 한다.

    model: 요청에 쓴 모델 이름 (Langfuse 단가표와 맞추려고 답에 적힌 날짜 붙은 이름 대신 쓴다).
    usage: OpenAI 답의 usage. dict 또는 OpenAI SDK 객체.
    """
    entry = _open_step.get()
    if entry is None or not usage:
        return
    try:
        if not isinstance(usage, dict):
            usage = usage.model_dump()
        prompt, completion = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
        cached = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    except (AttributeError, TypeError, ValueError):
        return  # 모양이 다른 답(로컬 모델 등)은 토큰 수만 잃는다
    total = entry["usage"]
    # 캐시된 입력은 단가가 따로라 input에서 빼서 따로 적는다 (같은 토큰이 두 번 계산되지 않게)
    for key, value in (("input", prompt - cached), ("input_cached_tokens", cached), ("output", completion)):
        total[key] = total.get(key, 0) + value
    entry["model"] = model


def enabled() -> bool:
    return (os.environ.get("LANGFUSE_TRACING_ENABLED", "true").strip().lower() != "false"
            and bool(os.environ.get("LANGFUSE_PUBLIC_KEY")) and bool(os.environ.get("LANGFUSE_SECRET_KEY")))


def developer() -> str:
    """같은 키를 여러 사람이 쓸 때 기록을 보낸 사람 이름. 없으면 빈 문자열."""
    return os.environ.get("LANGFUSE_DEVELOPER", "").strip()


class StepTimer:
    """worker_mode: 워커 실행 방식 이름. Langfuse에서 이 태그로 걸러 방식별 시간을 비교한다."""

    def __init__(self, run_id: str, worker_mode: str):
        self.run_id, self.worker_mode = run_id, worker_mode
        self.stage: str | None = None
        self.skip = False  # True면 보내지 않는다
        self.started = time.time_ns()
        self.steps: list[dict] = []  # 시작한 순서. parent는 감싼 단계의 위치(없으면 None)
        self.metadata: dict[str, str] = {}  # trace metadata로 보낼 짧은 값 (원문 없이, 예: 입력 가드레일 처리·규칙 이름)
        self._open: list[int] = []

    @contextmanager
    def step(self, name: str):
        index = len(self.steps)
        entry = {"name": name, "parent": self._open[-1] if self._open else None,
                 "start": time.time_ns(), "end": None, "error": None, "summary": {}, "model": None, "usage": {}}
        self.steps.append(entry)
        self._open.append(index)
        token = _open_step.set(entry)
        try:
            yield
        except BaseException as exc:
            entry["error"] = type(exc).__name__  # 오류 문장에는 광고 문구가 섞일 수 있어 종류만 남긴다
            raise
        finally:
            entry["end"] = time.time_ns()
            self._open.remove(index)
            _open_step.reset(token)

    def annotate(self, values: dict[str, str]) -> None:
        """trace metadata를 더한다. 광고 문구 같은 원문은 넣지 않는다."""
        self.metadata.update({key: str(value) for key, value in values.items()})

    def wrap(self, name: str, func, summarize=None):
        """func를 부를 때마다 단계로 기록한다. 기록을 켜지 않았으면 func를 그대로 돌려준다.

        summarize(result, *args, **kwargs) -> dict: 그 단계의 결과 요약 (개수·코드처럼 짧은 값만, 원문 금지).
        요약을 만들다 오류가 나면 요약만 빠지고 func 결과는 그대로 돌려준다.
        """
        if not enabled():
            return func

        @functools.wraps(func)
        def timed(*args, **kwargs):
            with self.step(name):
                result = func(*args, **kwargs)
                if summarize is not None:
                    self._summarize(self.steps[self._open[-1]], summarize, result, args, kwargs)
                return result
        return timed

    def _summarize(self, entry: dict, summarize, result, args, kwargs) -> None:
        try:
            values = summarize(result, *args, **kwargs) or {}
            entry["summary"] = {key: str(value) for key, value in values.items() if value is not None}
        except Exception as exc:  # noqa: BLE001 - 요약 실패는 요약만 잃는다
            logger.debug("단계 요약을 만들지 못했습니다 runId=%s step=%s error_type=%s",
                         self.run_id, entry["name"], type(exc).__name__)

    def finish(self, elapsed_seconds) -> None:
        """기록을 보낸다. elapsed_seconds(runId → 접수 뒤 지난 초)로 접수 시각을 구한다. 어떤 오류도 밖으로 내지 않는다."""
        end = time.time_ns()
        try:
            if self.skip or not self.steps or not enabled():
                return
            elapsed = elapsed_seconds(self.run_id)
            accepted = time.time_ns() - int(elapsed * 1e9) if elapsed is not None else self.started
            self._send(min(accepted, self.started), end)
        except Exception as exc:  # noqa: BLE001 - 기록 실패는 기록만 잃는다
            logger.warning("Langfuse 기록을 보내지 못했습니다 runId=%s error_type=%s", self.run_id, type(exc).__name__)

    def _send(self, accepted: int, end: int, exporter=None) -> None:
        from langfuse import Langfuse
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.trace.id_generator import RandomIdGenerator

        trace_id = int(Langfuse.create_trace_id(seed=self.run_id), 16)

        class RunIdGenerator(RandomIdGenerator):
            def generate_trace_id(self) -> int:
                return trace_id

        provider = TracerProvider(id_generator=RunIdGenerator(), shutdown_on_exit=False)
        # 이미 끝난 단계를 실제 시각으로 남기려고 OpenTelemetry span을 직접 만든다 (Langfuse SDK는 현재 시각만 쓴다).
        # Langfuse 클라이언트는 키마다 프로세스에 하나뿐이라, 만들거나 닫으면 다른 기능의 기록과 다음 심의 기록이 사라진다.
        # 그래서 클라이언트 없이 Langfuse의 OpenTelemetry 주소로 바로 보낸다
        if exporter is None:
            base_url = os.environ.get("LANGFUSE_BASE_URL", "https://cloud.langfuse.com").rstrip("/")
            login = f"{os.environ['LANGFUSE_PUBLIC_KEY']}:{os.environ['LANGFUSE_SECRET_KEY']}".encode()
            exporter = OTLPSpanExporter(endpoint=f"{base_url}/api/public/otel/v1/traces", timeout=SEND_TIMEOUT_SECONDS,
                                        headers={"Authorization": f"Basic {base64.b64encode(login).decode()}"})
        provider.add_span_processor(BatchSpanProcessor(exporter))
        tracer = provider.get_tracer("cosafy.step_timing")
        name = developer()
        common = {"langfuse.trace.name": f"심의 {self.stage or ''}".strip(),
                  "langfuse.trace.tags": [self.worker_mode, *([f"developer:{name}"] if name else [])],
                  "langfuse.trace.metadata.runId": self.run_id, "langfuse.trace.metadata.workerMode": self.worker_mode,
                  **({"langfuse.trace.metadata.developer": name} if name else {}),
                  **{f"langfuse.trace.metadata.{key}": value for key, value in self.metadata.items()}}

        def span(name, start, parent=None):
            context = trace.set_span_in_context(parent) if parent is not None else None
            return tracer.start_span(name, context=context, start_time=start, attributes=common)

        root = span("심의 전체 (접수→완료 통지)", accepted)
        span("워커 시작 대기", accepted, root).end(end_time=self.started)
        spans = []
        for entry in self.steps:
            item = span(entry["name"], entry["start"], root if entry["parent"] is None else spans[entry["parent"]])
            if entry.get("summary"):
                item.set_attributes({f"langfuse.observation.metadata.{key}": value
                                     for key, value in entry["summary"].items()})
            if entry["error"]:
                item.set_attributes({"langfuse.observation.level": "ERROR",
                                     "langfuse.observation.status_message": entry["error"]})
            if entry["usage"]:
                item.set_attributes({"langfuse.observation.type": "generation",
                                     "langfuse.observation.model.name": entry["model"],
                                     "langfuse.observation.usage_details": json.dumps(entry["usage"])})
            spans.append(item)
        for item, entry in zip(reversed(spans), reversed(self.steps)):
            item.end(end_time=entry["end"] or end)
        root.end(end_time=end)
        provider.shutdown()  # 남은 기록을 보내고 닫는다
