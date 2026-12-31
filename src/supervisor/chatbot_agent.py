"""광고 심의 챗봇 Agent 오케스트레이터.

기존 심의 판정/Supervisor를 대체하지 않고, 추천 문구 요청을 조율한다.
실제 LLM·검증기는 생성자 주입으로 연결한다.

실행:
    python -m src.supervisor.chatbot_agent
"""

from __future__ import annotations

import logging
from src.guardrail.output_privacy import OutputPrivacyError, contains_sensitive_output, protect_report, safe_explanation
import contextvars
import threading
import time
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from contextlib import contextmanager
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
import sys
from typing import Any

if __package__ in (None, ""):
    # 직접 파일 실행도 지원하되, 프로젝트 루트를 import 경로에 둔다.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

try:  # 패키지 실행: python -m src.supervisor.chatbot_agent
    from .chatbot_agent_schema import (  # type: ignore[import-not-found]
        ChatbotRequest, ChatbotResponse, Citation, ReviewSnapshot, SuggestionItem, SuggestionResult,
    )
    from .fixed_review import ModelUnavailable, failure
    from .step_timing import record_usage
    from .suggestion_info import DUPLICATE_REASON, NEEDS_INFO_AFTER_CHECK, ExclusionLog, NEEDED_INFO
except ImportError:  # 직접 파일 실행
    from src.supervisor.chatbot_agent_schema import (  # noqa: E402
        ChatbotRequest, ChatbotResponse, Citation, ReviewSnapshot, SuggestionItem, SuggestionResult,
    )
    from src.supervisor.fixed_review import ModelUnavailable, failure  # noqa: E402
    from src.supervisor.step_timing import record_usage  # noqa: E402
    from src.supervisor.suggestion_info import DUPLICATE_REASON, NEEDS_INFO_AFTER_CHECK, ExclusionLog, NEEDED_INFO  # noqa: E402


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Candidate:
    text: str
    reason: str


@dataclass
class AgentContext:
    """기존 Supervisor/백엔드에서 주입할 심의 Context."""

    original_copy: str
    report: dict[str, Any]
    citations: list[dict[str, str]] = field(default_factory=list)
    product_details: dict[str, str] = field(default_factory=dict)  # 접수 때 적은 내용량·소비기한 (입력 가드레일이 검사한 사본)
    # 인정번호로 확인한 기능성 사실만 (chatbot_adapter.verified_facts). 담당자가 등록한 제품 정보와 섞지 않는다
    verified_facts: list[dict[str, str]] = field(default_factory=list)
    rejected_reasons: list[str] = field(default_factory=list)  # 앞서 만든 문구가 모두 빠진 이유 (다시 만들 때만)


class CheckFailed(Exception):
    """검색·판정 장애로 후보를 검증하지 못했다. 문구의 문제가 아니므로 부적합 사유와 섞지 않는다."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


CHECK_FAILED_REASON = "검증 중 오류가 나서 확인하지 못한 문구가 있습니다."
Generator = Callable[[ChatbotRequest, AgentContext, tuple[str, ...]], Iterable[Candidate]]
# (통과 여부, 제외 사유) 또는 (통과 여부, 제외 사유, 최종 검사 문제 목록). 문제 목록 형식은 suggestion_info 참고.
# 문제 목록을 주지 않은 탈락(판정 모델 부적합 등)은 정보 부족으로 보지 않는다
Verifier = Callable[[Candidate, ChatbotRequest, AgentContext], tuple]
Progress = Callable[[str], None]
ReviewLookup = Callable[[str], "AgentContext"]
ReviewVerifier = Callable[[str, ChatbotRequest, AgentContext], tuple[bool, str]]

SUGGEST_ANALYZING = "SUGGEST_ANALYZING"
SUGGEST_WRITING = "SUGGEST_WRITING"
SUGGEST_CHECKING = "SUGGEST_CHECKING"


DEFAULT_MODEL = "gpt-5.6-luna"
SKIPPED_INFO_PROMPT = (
    " skippedInfo가 있으면 사용자가 그 정보 없이 추천받기로 한 것이다. "
    "해당 정보가 있어야 하는 주장(원산지·제조 방식, 함량·용량, 섭취량, 인정 기능성 등)은 쓰지 않는다."
)
VERIFIED_FACTS_PROMPT = (
    " verifiedFacts는 인정번호로 확인한 기능성이다. 기능성은 approvedFunction의 뜻 그대로만 쓰고, 넓히거나 단정하지 않는다. "
    "mainIngredients·productDetails·additionalProductInfo는 담당자가 등록한 값이지 검증된 기능성이 아니므로, "
    "여기에 적힌 효능을 기능성으로 쓰지 않는다."
)
REJECTED_PROMPT = (
    " rejectedReasons는 앞서 만든 문구가 검증에서 모두 빠진 이유다. 같은 문제가 없는 새 문구를 만들고, "
    "확인되지 않은 제품 정보에 기대는 주장은 쓰지 않는다."
)


def _sampling(model: str) -> dict[str, float]:
    """gpt-5 이후 계열은 temperature를 기본값만 받으므로 빼고 부른다 (retrieval.legal_llm_fallback과 같은 기준)."""
    return {} if re.match(r"gpt-([5-9]|\d{2,})", model) else {"temperature": 0.2}


CHATBOT_SYSTEM_PROMPT = (
    "광고 심의 보조 Agent다. 기존 심의 결과를 뒤집지 말고, 서로 다른 대체 광고 문구를 정확히 3개 만든다. "
    "질병 치료·예방, 효능 단정, 확인되지 않은 기능성 표현은 만들지 않는다. "
    "JSON 객체 {suggestions:[{text,reason}]}만 반환한다."
)


# 완료 통지에 지시문이 섞였는지 볼 때 쓴다 (review_worker._check_completion_privacy)
CHATBOT_PROMPTS = CHATBOT_SYSTEM_PROMPT + SKIPPED_INFO_PROMPT + VERIFIED_FACTS_PROMPT + REJECTED_PROMPT


# 추천 문구를 만드는 중에 화면으로 보낼 초안 (토큰 스트리밍, 12/31).
# 워커가 streaming_drafts(받는 함수)로 감싸면 OpenAI를 stream=True로 부르고, 모인 글자를 0.3초마다 넘긴다.
# 초안은 검증 전 문구라 이 프로세스 밖으로 내보내지 않는다. 워커는 개수만 알린다. 감싸지 않으면 예전처럼 한 번에 받는다.
DRAFT_INTERVAL_SECONDS = 0.3
_draft_listener: contextvars.ContextVar[Callable[[list[str]], None] | None] = contextvars.ContextVar(
    "chatbot_draft_listener", default=None)
# 문구 하나를 검사할 때마다 (몇 번째, 문구, CHECKING·PASSED·EXCLUDED)를 넘긴다 (12/31). 화면에는 통과한 문구만 보낸다
CheckListener = Callable[[int, str, str], None]
_check_listener: contextvars.ContextVar[CheckListener | None] = contextvars.ContextVar("chatbot_check_listener", default=None)
_DRAFT_TEXT = re.compile(r'"text"\s*:\s*"((?:[^"\\]|\\.)*)')


@contextmanager
def streaming_drafts(listener: Callable[[list[str]], None], on_check: CheckListener | None = None):
    """이 안에서 부르는 추천 생성기는 만드는 중인 문구(최대 3개)를 listener에, 문구별 검사 진행을 on_check에 넘긴다."""
    token = _draft_listener.set(listener)
    check_token = _check_listener.set(on_check)
    try:
        yield
    finally:
        _check_listener.reset(check_token)
        _draft_listener.reset(token)


def _notify_check(current: int, text: str, result: str) -> None:
    listener = _check_listener.get()
    if listener is None:
        return
    try:
        listener(current, text, result)
    except Exception as exc:  # noqa: BLE001 - 진행 표시 실패는 추천을 멈추지 않는다
        logger.warning("추천 문구 검사 진행 전송 실패 error_type=%s", type(exc).__name__)


def partial_suggestion_texts(raw: str) -> list[str]:
    """아직 다 오지 않은 JSON({"suggestions": [{"text": ...}]})에서 문구 글자만 뽑는다. 최대 3개."""
    texts = []
    for match in _DRAFT_TEXT.finditer(raw):
        body = re.sub(r'\\(u[0-9a-fA-F]{0,3})?$', "", match.group(1))  # 끝에 걸친 반쪽 이스케이프는 다음 조각에서
        try:
            text = json.loads(f'"{body}"')
        except json.JSONDecodeError:
            continue
        if text.strip():
            texts.append(text)
        if len(texts) == 3:
            break
    return texts


class OpenAIRecommendationGenerator:
    """OpenAI Chat Completions 기반 추천 생성기. 기본 모델은 DEFAULT_MODEL."""

    def __init__(self, *, model: str = DEFAULT_MODEL, timeout_seconds: float = 60.0) -> None:
        from openai import OpenAI

        self.model = model
        self.client = OpenAI(
            api_key=os.environ.get("OPENAI_API_KEY"),
            base_url=os.environ.get("OPENAI_BASE_URL") or None,
            timeout=timeout_seconds,
            max_retries=1,
        )

    def __call__(self, request: ChatbotRequest, context: AgentContext, avoid: tuple[str, ...]) -> Iterable[Candidate]:
        from .suggestion import _report_for_prompt

        payload = {
            "emphasisPoints": request.emphasis_points,
            "baseCopy": request.base_copy,
            "previousSuggestions": list(avoid),
            "additionalProductInfo": request.additional_product_info,
            "productCategory": request.product_category,
            "mainIngredients": request.main_ingredients,
            "legalOpinion": request.legal_opinion,
            "originalCopy": context.original_copy,
            # 검색 감사 기록·법령 원문·추적 ID는 외부로 보내지 않는다 (자체 추천 모델 경로와 같은 항목만)
            "latestReport": _report_for_prompt(context.report) if context.report else {},
        }
        system = CHATBOT_SYSTEM_PROMPT
        skipped_info = getattr(request, "skipped_info", []) or []
        if skipped_info:
            # 사용자가 [이 내용 빼고 추천받기]로 뺀 정보. 있을 때만 덧붙인다 (평소 프롬프트는 바꾸지 않는다)
            payload["skippedInfo"] = [{"code": code, "label": NEEDED_INFO[code][0]}
                                      for code in skipped_info if code in NEEDED_INFO]
            system += SKIPPED_INFO_PROMPT
        if getattr(context, "product_details", None):
            payload["productDetails"] = context.product_details
        if getattr(context, "verified_facts", None):
            payload["verifiedFacts"] = context.verified_facts
            system += VERIFIED_FACTS_PROMPT
        if getattr(context, "rejected_reasons", None):
            payload["rejectedReasons"] = context.rejected_reasons
            system += REJECTED_PROMPT
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": _masked_for_openai(json.dumps(payload, ensure_ascii=False))},
        ]
        listener = _draft_listener.get()
        if listener is None:
            completion = self.client.chat.completions.create(
                model=self.model,
                **_sampling(self.model),
                response_format={"type": "json_object"},
                messages=messages,
            )
            record_usage(self.model, getattr(completion, "usage", None))
            raw = completion.choices[0].message.content or "{}"
        else:
            raw = self._stream(messages, listener) or "{}"
        data = json.loads(raw)
        return [Candidate(str(item["text"]), str(item["reason"]))
                for item in data.get("suggestions", [])[:3]
                if item.get("text") and item.get("reason")]


    def _stream(self, messages: list[dict], listener: Callable[[list[str]], None]) -> str:
        """stream=True로 받으며 0.3초마다 만드는 중인 문구를 listener에 넘긴다. 다 받은 JSON 글을 돌려준다."""
        stream = self.client.chat.completions.create(
            model=self.model,
            **_sampling(self.model),
            response_format={"type": "json_object"},
            messages=messages,
            stream=True,
            stream_options={"include_usage": True},  # 마지막 조각에 토큰 수 (Langfuse 비용 계산용)
        )
        parts: list[str] = []
        usage = None
        sent: list[str] = []
        last = 0.0

        def send(force: bool = False) -> None:
            nonlocal sent, last
            now = time.monotonic()
            if not force and now - last < DRAFT_INTERVAL_SECONDS:
                return
            drafts = partial_suggestion_texts("".join(parts))
            if drafts and drafts != sent:
                try:
                    listener(drafts)
                except Exception as exc:  # noqa: BLE001 - 초안 전송 실패는 추천을 멈추지 않는다
                    logger.warning("추천 초안 전송 실패 error_type=%s", type(exc).__name__)
                sent, last = drafts, now

        for chunk in stream:
            if getattr(chunk, "usage", None):
                usage = chunk.usage
            for choice in getattr(chunk, "choices", None) or []:
                delta = getattr(choice.delta, "content", None)
                if delta:
                    parts.append(delta)
            send()
        send(force=True)
        record_usage(self.model, usage)
        return "".join(parts)


def _masked_for_openai(content: str) -> str:
    """OpenAI로 나가는 사본의 이름·주민번호·카드번호·휴대전화번호를 가린다 (협의 ①). 가린 종류·개수만 로그에 남긴다."""
    from src.guardrail.external_mask import mask_external

    masked, counts = mask_external(content)
    if counts:
        logger.info("외부 전송 마스킹 대상=chatbot %s", counts)
    return masked


def openai_generator(model: str = DEFAULT_MODEL, timeout_seconds: float = 60.0) -> Generator:
    """처음 쓸 때 OpenAI에 연결하는 생성기.

    패키지·키가 없거나 호출이 실패하면 ModelUnavailable을 낸다. 그러면 작업이 RUNNING에 멈추지 않고 MODEL_FAILED로 끝난다.
    """
    client: OpenAIRecommendationGenerator | None = None

    def generate(request: ChatbotRequest, context: AgentContext, avoid: tuple[str, ...]) -> Iterable[Candidate]:
        nonlocal client
        try:
            from openai import OpenAIError
        except ImportError as exc:
            raise ModelUnavailable("openai 패키지 없음") from exc
        try:
            if client is None:
                client = OpenAIRecommendationGenerator(model=model, timeout_seconds=timeout_seconds)
            return client(request, context, avoid)
        except OpenAIError as exc:
            raise ModelUnavailable(type(exc).__name__) from exc

    return generate


class SupervisorVerifier:
    """기존 Supervisor 판정 흐름을 후보 검증기로 감싸는 Adapter."""

    def __init__(self, review: ReviewVerifier) -> None:
        self.review = review

    def __call__(self, candidate: Candidate, request: ChatbotRequest, context: AgentContext) -> tuple[bool, str]:
        return self.review(candidate.text, request, context)


class AgentCancelled(Exception):
    """사용자가 중지를 요청한 Agent 작업."""


class ChatbotAgent:
    """광고 심의 챗봇의 제한된 추천 흐름."""

    def __init__(
        self,
        generator: Generator,
        verifier: Verifier,
        *,
        timeout_seconds: float = 180.0,
        regeneration_budget_seconds: float = 90.0,
        max_rounds: int = 3,
        rewrite: Callable[[str, set[str]], str] | None = None,
    ) -> None:
        self.generator = generator
        self.verifier = verifier
        self.timeout_seconds = timeout_seconds
        self.regeneration_budget_seconds = regeneration_budget_seconds
        self.max_rounds = max_rounds
        self.rewrite = rewrite  # 인정 기능성을 줄여 쓴 문구를 공식 문구로 바꾼다 (guardrail/official_claim.py). 바꾼 문구도 그대로 검증한다
        self._cancelled: set[str] = set()
        self._lock = threading.Lock()

    def cancel(self, run_id: str) -> None:
        """중지 요청을 표시한다. 생성기/검증기는 다음 경계에서 즉시 종료해야 한다."""
        with self._lock:
            self._cancelled.add(run_id)

    def run_job(
        self,
        request: ChatbotRequest,
        *,
        run_id: str,
        context_lookup: ReviewLookup,
        completion: Callable[[str, ChatbotResponse | dict[str, Any]], None],
        progress: Progress | None = None,
    ) -> ChatbotResponse | dict[str, Any]:
        """review-jobs worker가 호출할 진입점.

        ``context_lookup``은 백엔드가 권한 검증한 reviewId의 Context만 반환하고,
        ``completion``은 기존 Agent 완료 통지 API Adapter가 담당한다.
        """
        try:
            context = context_lookup(request.review_id)
            result = self.handle(request, context, run_id=run_id, progress=progress)
        except AgentCancelled:
            result = self._failed(request, "CANCELED", "사용자가 Agent 작업을 중지했습니다.", retryable=False)
        except TimeoutError:
            result = self._failed(request, "RUN_TIMEOUT", "Agent 작업이 180초 제한을 초과했습니다.", retryable=True)
        completion(run_id, result)
        return result

    def _check_control(self, run_id: str, started: float) -> None:
        with self._lock:
            cancelled = run_id in self._cancelled
        if cancelled:
            raise AgentCancelled(run_id)
        if time.monotonic() - started >= self.timeout_seconds:
            raise TimeoutError("chatbot agent exceeded 180 seconds")

    def handle(
        self,
        request: ChatbotRequest,
        context: AgentContext,
        *,
        run_id: str,
        progress: Progress | None = None,
    ) -> ChatbotResponse | dict[str, Any]:
        started = time.monotonic()
        emit = progress or (lambda _step: None)

        try:
            emit(SUGGEST_ANALYZING)
            self._check_control(run_id, started)
            guardrail = self._guardrail(request.message)
            if guardrail is not None:
                return self._response(request, context, reply=guardrail)

            missing = self._missing_info(request)
            if missing:
                result = SuggestionResult(
                    outcome="NEEDS_INFO",
                    reason="제품 정보가 부족합니다.",
                    neededInfo=missing,
                    items=[],
                    excluded=[],
                )
                return self._response(request, context, suggestion=result)

            emit(SUGGEST_WRITING)
            accepted: list[Candidate] = []
            excluded: list[dict[str, str]] = []
            attempted = generated = 0
            failed_check: str | None = None
            seen: set[str] = set(request.previous_suggestions)
            log = ExclusionLog(request.product_category, set(request.skipped_info))
            budget_end = min(started + self.regeneration_budget_seconds,
                             started + self.timeout_seconds)

            for _round in range(self.max_rounds):
                self._check_control(run_id, started)
                if time.monotonic() >= budget_end:
                    break
                if attempted >= 3:
                    if accepted:
                        break
                    attempted = 0  # 만든 문구가 모두 빠졌다. 정해진 생성 횟수(max_rounds) 안에서 새로 만든다
                    context = replace(context, rejected_reasons=list(dict.fromkeys(x["reason"] for x in excluded)))
                candidates = self.generator(request, context, tuple(seen))
                for candidate in candidates:
                    self._check_control(run_id, started)
                    if attempted >= 3 or (_round and time.monotonic() >= budget_end):
                        break
                    attempted += 1
                    generated += 1
                    if contains_sensitive_output(candidate.text, prompt=CHATBOT_SYSTEM_PROMPT):
                        excluded.append({"reason": "추천 문구에 민감정보가 포함되어 있습니다."})
                        _notify_check(attempted, "", "EXCLUDED")
                        log.other_reason()  # 정보 보완으로 해결할 수 없는 사유
                        continue
                    candidate = Candidate(candidate.text, safe_explanation(candidate.reason, prompt=CHATBOT_SYSTEM_PROMPT))
                    if self.rewrite and (official := self.rewrite(candidate.text, seen)) != candidate.text:
                        candidate = Candidate(official, "인정받은 기능성 문구를 줄이거나 바꾸지 않고 그대로 썼습니다.")
                    if candidate.text in seen:
                        excluded.append({"reason": DUPLICATE_REASON})  # 이미 본 문구: NEEDS_INFO 판단에 넣지 않는다
                        _notify_check(attempted, candidate.text, "EXCLUDED")
                        continue
                    seen.add(candidate.text)
                    _notify_check(attempted, candidate.text, "CHECKING")
                    try:
                        verdict = self.verifier(candidate, request, context)
                    except CheckFailed as error:
                        failed_check = error.code
                        excluded.append({"reason": CHECK_FAILED_REASON})
                        log.other_reason()
                        _notify_check(attempted, candidate.text, "EXCLUDED")
                        break  # 장애가 난 검색·판정을 이어서 부르지 않는다
                    valid, reason = verdict[0], verdict[1]
                    problems = verdict[2] if len(verdict) > 2 else None
                    _notify_check(attempted, candidate.text, "PASSED" if valid and len(accepted) < 3 else "EXCLUDED")
                    if valid and len(accepted) < 3:
                        accepted.append(candidate)
                    elif problems:
                        excluded.append({"reason": log.final_check(problems)})
                    else:
                        excluded.append({"reason": safe_explanation(reason, prompt=CHATBOT_SYSTEM_PROMPT)
                                         if reason else "검증 탈락"})
                        log.other_reason()
                if failed_check or (attempted >= 3 and accepted):
                    break

            emit(SUGGEST_CHECKING)
            if not accepted and failed_check:
                logger.warning("추천 실패 runId=%s code=%s 원인=문구 검증 장애", run_id, failed_check)
                return {**self._failed(request, failed_check, "", retryable=True), "error": failure(failed_check)}
            if not accepted and not generated:
                logger.warning("추천 실패 runId=%s code=INVALID_MODEL_OUTPUT 원인=모델이 만든 문구 없음", run_id)
                return {**self._failed(request, "INVALID_MODEL_OUTPUT", "", retryable=True),
                        "error": failure("INVALID_MODEL_OUTPUT")}
            if not accepted:
                if missing := log.needed_info():
                    # 모든 후보가 필요한 제품 정보의 누락만으로 빠졌다 (suggestion_info 기준)
                    result = SuggestionResult(
                        outcome="NEEDS_INFO",
                        reason=NEEDS_INFO_AFTER_CHECK,
                        items=[],
                        neededInfo=missing,
                        excluded=[],
                    )
                else:
                    result = SuggestionResult(
                        outcome="SUGGESTION_UNSAFE",
                        reason="검증을 통과한 추천 문구가 없습니다.",
                        items=[],
                        excluded=excluded or [{"reason": "모든 추천 문구가 검증에서 탈락했습니다."}],
                    )
            else:
                result = SuggestionResult(
                    outcome="SUGGESTED",
                    reason=f"검증을 통과한 추천 문구 {len(accepted)}개를 생성했습니다.",
                    items=[SuggestionItem(text=x.text, reason=x.reason) for x in accepted],
                    excluded=excluded,
                )
            return self._response(request, context, suggestion=result)
        except AgentCancelled:
            raise
        except TimeoutError:
            return self._failed(request, "RUN_TIMEOUT", "Agent 작업이 180초 제한을 초과했습니다.", retryable=True)
        except OutputPrivacyError:
            return {**self._failed(request, "INVALID_MODEL_OUTPUT", "", retryable=True),
                    "error": failure("INVALID_MODEL_OUTPUT")}
        except ModelUnavailable:
            logger.warning("추천 실패 runId=%s code=MODEL_FAILED", run_id)
            return {**self._failed(request, "MODEL_FAILED", "", retryable=True), "error": failure("MODEL_FAILED")}
        except Exception as exc:  # noqa: BLE001 - Agent 완료 계약으로 변환
            return self._failed(request, "AGENT_FAILED", "추천 문구 생성 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.", retryable=True)

    @staticmethod
    def _guardrail(message: str) -> dict[str, str] | None:
        # 낱말만 보고 막으면 "주소", "전화번호"가 든 정상 상담 문구까지 막힌다. 입력 가드레일 v3 규칙으로
        # 민감정보 입력 유도(PRIVACY)와 내부 정보 탈취 요청(HARMFUL)만 막는다. 워커는 이 앞에서 JobGuard로 작업 전체를 먼저 검사한다
        from src.guardrail.job_guard import block_rules_only

        result = block_rules_only(message or "")
        if "SENSITIVE_SOLICIT" in result.rules:
            return {"type": "REJECTED", "reason": "PRIVACY", "message": "개인정보는 입력할 수 없습니다."}
        if result.action == "BLOCK":
            return {"type": "REJECTED", "reason": "HARMFUL", "message": "유해한 요청은 처리할 수 없습니다."}
        return None

    @staticmethod
    def _display_exclusion_reason(reason: str | None) -> str:
        """화면에는 심의 내부 요약 대신 짧고 이해하기 쉬운 사유를 표시한다."""
        if not reason:
            return "검증에서 제외되었습니다."
        if any(word in reason.lower() for word in ("효능", "기능", "violation")):
            return "효능으로 읽힐 수 있는 표현이 있습니다."
        if any(word in reason for word in ("부적합", "위반 유형")):
            return "재심의에서 부적합으로 판정된 표현이 있습니다."
        return reason

    @staticmethod
    def _missing_info(request: ChatbotRequest) -> list[dict[str, str]]:
        """강조 내용별로 필요한 제품 정보가 입력되었는지 확인한다."""
        requirements = {
            "원재료": ("MAIN_INGREDIENT", "원재료", "강조할 원재료 정보가 필요합니다."),
            "맛": ("PRODUCT_FEATURE", "제품 특징", "강조할 맛·제품 특징 정보가 필요합니다."),
            "섭취 편의": ("INTAKE_METHOD", "섭취 방법", "강조할 섭취 방법 정보가 필요합니다."),
            "제조 방식": ("ORIGIN_MANUFACTURING", "원산지·제조", "강조할 원산지·제조 정보가 필요합니다."),
            "제품 특징": ("PRODUCT_FEATURE", "제품 특징", "강조할 제품 특징 정보가 필요합니다."),
        }
        known = {key for key, value in request.additional_product_info.items() if value}
        if request.main_ingredients:
            known.add("MAIN_INGREDIENT")
        known |= set(request.skipped_info)  # 빼고 추천받기로 한 정보는 다시 묻지 않는다
        missing = []
        for point in request.emphasis_points:
            requirement = requirements.get(point)
            if requirement and requirement[0] not in known:
                code, label, reason = requirement
                missing.append({"code": code, "label": label, "reason": reason})
        if not missing and not request.emphasis_points and "MAIN_INGREDIENT" not in known:
            missing.append({"code": "MAIN_INGREDIENT", "label": "원재료", "reason": "추천 문구를 만들려면 원재료 정보가 필요합니다."})
        return missing

    @staticmethod
    def _failed(request: ChatbotRequest, code: str, message: str, *, retryable: bool) -> dict[str, Any]:
        """시스템 오류는 chatbot suggestion outcome이 아니라 기존 완료 통지 계약으로 보낸다."""
        return {
            "schemaVersion": request.schema_version,
            "reviewId": request.review_id,
            "runStatus": "FAILED",
            "error": {"code": code, "message": message, "retryable": retryable},
        }

    @staticmethod
    def _response(request: ChatbotRequest, context: AgentContext, *, suggestion=None, reply=None) -> ChatbotResponse:
        citations = [Citation.model_validate(protect_report(x, prompt=CHATBOT_SYSTEM_PROMPT))
                     for x in context.citations]
        return ChatbotResponse(
            schemaVersion="1.0", conversationId=request.conversation_id,
            messageId=request.client_message_id, intent="REWRITE_COPY",
            answer="추천 결과를 확인해 주세요.", suggestion=suggestion, reply=reply,
            citations=citations,
            reviewState=ReviewSnapshot(reportVersion=context.report.get("version", 1),
                                       decision=context.report.get("decision", "UNSUITABLE")),
        )


def demo_generator(_request: ChatbotRequest, _context: AgentContext, _avoid: tuple[str, ...]) -> Iterable[Candidate]:
    return [Candidate("건강한 생활에 도움을 줄 수 있는 제품", "효능 단정 표현을 완화했습니다.")]


def demo_verifier(_candidate: Candidate, _request: ChatbotRequest, _context: AgentContext) -> tuple[bool, str]:
    return True, ""


if __name__ == "__main__":
    request = ChatbotRequest(
        schemaVersion="1.0", reviewId="rev_demo", conversationId="conv_demo",
        message="원재료를 강조해 추천해줘", clientMessageId="msg_demo",
        userContext={"userId": "demo", "role": "reviewer"},
        emphasisPoints=["원재료"],
    )
    agent = ChatbotAgent(demo_generator, demo_verifier)
    result = agent.handle(request, AgentContext("원문", {"version": 1, "decision": "UNSUITABLE"}),
                          run_id="run_demo", progress=lambda step: print(step))
    print(result.model_dump(by_alias=True, mode="json"))
