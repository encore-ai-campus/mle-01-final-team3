"""OpenAI 직접 호출과 로컬 OpenAI 호환 모델의 요청 옵션."""

from urllib.parse import urlsplit


def is_openai_api(base_url: str) -> bool:
    return urlsplit(base_url).hostname == "api.openai.com"


def chat_payload(base_url: str, model: str, messages: list[dict], schema: dict,
                 schema_name: str, token_limit: int, frequency_penalty: float | None = None) -> dict:
    """frequency_penalty: 로컬 모델(vLLM)에만 넣는 반복 억제 값. None이면 넣지 않는다 (OpenAI 요청에는 넣지 않는다)."""
    format_options = {"name": schema_name, "schema": schema}
    if is_openai_api(base_url):
        format_options["strict"] = True
        return {
            "model": model, "messages": messages,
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
    return payload
