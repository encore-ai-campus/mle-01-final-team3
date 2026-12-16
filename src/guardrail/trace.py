"""가드레일 실행 이력 → Langfuse (가드레일 협의 ⑥ B안, 2026-12-16).

- 한 심의 실행(runId)이 Langfuse 트레이스 하나다. 트레이스 ID는 runId로 정해지므로(create_trace_id(seed=runId))
  같은 runId의 기록은 어디서 남겨도 한 트레이스에 모인다.
- 기록 하나는 `guardrail` 관측이다: guardrail.input(입력 레일), guardrail.external_mask(외부 전송 마스킹),
  guardrail.consistency(판정 일관성 점검).
- **광고 원문, 가린 값, 판정 이유는 보내지 않는다.** 처리 결과·규칙 이름·종류별 개수·글자 수·시간만 보낸다.
- 키(LANGFUSE_PUBLIC_KEY·LANGFUSE_SECRET_KEY)가 없거나 AGENT_GUARDRAIL_TRACE=off면 아무것도 하지 않는다.
- 전송은 SDK가 백그라운드로 모아서 보낸다. 워커는 작업마다 프로세스가 끝나므로 run() 끝에서 flush한다(완료 통지 뒤).
- 기록 실패는 심의에 영향을 주지 않는다 (경고 로그 한 번).
"""
from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

logger = logging.getLogger(__name__)

_current: ContextVar[dict | None] = ContextVar("guardrail_run", default=None)
_client: Any = None
_client_ready = False
_warned = False


def _langfuse():
    """Langfuse 클라이언트 (처음 쓸 때 한 번 만든다). 쓰지 않으면 None."""
    global _client, _client_ready
    if _client_ready:
        return _client
    _client_ready = True
    if os.getenv("AGENT_GUARDRAIL_TRACE", "on").strip().lower() == "off":
        return None
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        return None
    try:
        from langfuse import Langfuse
        _client = Langfuse()
    except Exception as exc:  # noqa: BLE001 - 의존성 없음·설정 오류
        logger.warning("가드레일 이력을 Langfuse에 보내지 않습니다: %s", type(exc).__name__)
        _client = None
    return _client


@contextmanager
def guardrail_run(run_id: str, **attributes: Any) -> Iterator[dict]:
    """이 안에서 남긴 기록은 runId 트레이스에 붙는다. 끝날 때 보낸다."""
    context = {"runId": run_id, **attributes}
    token = _current.set(context)
    try:
        yield context
    finally:
        _current.reset(token)
        flush()


def set_attributes(**attributes: Any) -> None:
    """나중에 알게 된 값(예: stage)을 현재 실행에 더한다."""
    context = _current.get()
    if context is not None:
        context.update(attributes)


def record(name: str, output: dict, level: str = "DEFAULT") -> None:
    """현재 실행(runId)에 가드레일 기록 하나를 남긴다. 원문이 든 값은 넣지 말 것."""
    global _warned
    context = _current.get()
    if context is None:
        return
    client = _langfuse()
    if client is None:
        return
    try:
        trace_id = client.create_trace_id(seed=context["runId"])
        observation = client.start_observation(
            trace_context={"trace_id": trace_id}, name=name, as_type="guardrail", output=output,
            metadata={key: value for key, value in context.items()}, level=level)
        observation.end()
    except Exception as exc:  # noqa: BLE001 - 기록 실패는 심의에 영향 없음
        if not _warned:
            _warned = True
            logger.warning("가드레일 이력 기록 실패 (이후 같은 경고는 생략): %s", type(exc).__name__)


def flush() -> None:
    client = _client if _client_ready else None
    if client is None:
        return
    try:
        client.flush()
    except Exception as exc:  # noqa: BLE001
        logger.warning("가드레일 이력 전송 실패: %s", type(exc).__name__)


def _reset_for_tests(client: Any = None) -> None:
    global _client, _client_ready, _warned
    _client, _client_ready, _warned = client, client is not None, False
