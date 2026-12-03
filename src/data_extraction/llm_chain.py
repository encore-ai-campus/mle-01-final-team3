"""LangChain(LCEL)으로 LLM 추출·검증을 호출한다.

체인: ChatPromptTemplate(system + human) | ChatOpenAI(JSON 모드, temperature=0) | PydanticOutputParser

- 출력 형식은 각 모듈의 Pydantic 모델(LLMExtraction, VerifyResponse)로 검증한다. 형식이 틀리면 예외를 올려
  호출한 쪽이 실패 레코드로 남긴다(--resume 때 다시 추출).
- 시스템 프롬프트에는 JSON 예시의 중괄호가 있어 템플릿 변수로 읽히지 않도록 SystemMessage 를 그대로 넣는다.
- 토큰 사용량은 콜백(TokenUsageCallback)이 스레드 안전하게 누적한다.

실행: env OPENAI_API_KEY 필요, OPENAI_BASE_URL 선택.
"""
from __future__ import annotations

from collections import Counter
from threading import Lock
from typing import Any, TypeVar

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import SystemMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.outputs import LLMResult
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

JSON_MODE = {"response_format": {"type": "json_object"}}


class TokenUsageCallback(BaseCallbackHandler):
    """LLM 호출 수와 입력·출력 토큰을 누적한다. 병렬 추출에서 함께 쓰므로 잠금을 건다."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.usage: Counter = Counter()

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        prompt = completion = 0
        for generations in response.generations:
            for gen in generations:
                meta = getattr(getattr(gen, "message", None), "usage_metadata", None) or {}
                prompt += meta.get("input_tokens", 0) or 0
                completion += meta.get("output_tokens", 0) or 0
        with self._lock:
            self.usage["calls"] += 1
            self.usage["prompt_tokens"] += prompt
            self.usage["completion_tokens"] += completion


class LangChainLLM:
    """추출·검증 모듈이 공유하는 LLM 실행기. JSON 모드 채팅 모델 하나에 프롬프트별 체인을 만든다."""

    def __init__(self, chat_model: BaseChatModel) -> None:
        self.model = chat_model.bind(**JSON_MODE)
        self.usage_callback = TokenUsageCallback()

    @property
    def usage(self) -> Counter:
        return self.usage_callback.usage

    def chain(self, system_prompt: str, schema: type[T]):
        prompt = ChatPromptTemplate.from_messages([
            SystemMessage(content=system_prompt),
            ("human", "{user_prompt}"),
        ])
        return prompt | self.model | PydanticOutputParser(pydantic_object=schema)

    def invoke(self, system_prompt: str, user_prompt: str, schema: type[T]) -> T:
        return self.chain(system_prompt, schema).invoke(
            {"user_prompt": user_prompt}, config={"callbacks": [self.usage_callback]})


def openai_llm(model: str, max_retries: int = 5) -> LangChainLLM:
    """OpenAI 채팅 모델로 실행기를 만든다(지연 import: mock 실행에는 langchain-openai 불필요)."""
    from langchain_openai import ChatOpenAI
    return LangChainLLM(ChatOpenAI(model=model, temperature=0, max_retries=max_retries))
