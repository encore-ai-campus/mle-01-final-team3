"""OpenAI 직접 호출과 로컬 OpenAI 호환 모델의 요청 옵션."""

import logging
from urllib.parse import urlsplit

from fvsrc.guardrail.external_mask import mask_content

logger = logging.getLogger(__name__)
# 판정 요청에서 가리지 않는 칸: 법령 근거와 인정 원료 원문 (공개 기록이며 사용자 입력이 아니다)
_PUBLIC_FIELDS = ("evidence", "productFacts")


def _masked_messages(messages: list[dict]) -> list[dict]:
    """OpenAI로 나가는 사본의 user 메시지를 가린다 (CP38-3). 팀 모델 서버로 가는 요청은 바꾸지 않는다."""
    out, total = [], {}
    for message in messages:
        if message.get("role") == "user" and isinstance(message.get("content"), str):
            content, counts = mask_content(message["content"], keep=_PUBLIC_FIELDS)
            message = {**message, "content": content}
            for kind, n in counts.items():
                total[kind] = total.get(kind, 0) + n
        out.append(message)
    if total:
        logger.info("외부 전송 마스킹 대상=openai_model %s", total)
    return out


def is_openai_api(base_url: str) -> bool:
    return urlsplit(base_url).hostname == "api.openai.com"


def chat_payload(base_url: str, model: str, messages: list[dict], schema: dict,
                 schema_name: str, token_limit: int, frequency_penalty: float | None = None,
                 thinking: bool | None = None) -> dict:
    """thinking: 생각 과정을 켜고 끄는 모델(Gemma 4 등)에만 준다. None이면 넣지 않는다.
    frequency_penalty: 로컬 모델(vLLM)에만 넣는 반복 억제 값. None이면 넣지 않는다 (OpenAI 요청에는 넣지 않는다)."""
    format_options = {"name": schema_name, "schema": schema}
    if is_openai_api(base_url):
        format_options["strict"] = True
        return {
            "model": model, "messages": _masked_messages(messages),
            "max_completion_tokens": token_limit,
            "reasoning_effort": "none",
            "response_format": {"type": "json_schema", "json_schema": format_options},
        }
    payload = {
        "model": model, "messages": messages,
        "temperature": 0, "max_tokens": token_limit,
        "response_format": {"type": "json_schema", "json_schema": format_options},
    }
    if frequency_penalty is not None:
        payload["frequency_penalty"] = frequency_penalty
    if thinking is not None:
        payload["chat_template_kwargs"] = {"enable_thinking": thinking}
    return payload
