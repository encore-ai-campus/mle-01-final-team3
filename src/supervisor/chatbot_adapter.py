"""chatbot_agent.py와 기존 review-jobs/completion 계약 사이의 Adapter.

현재는 scripts 단계에서 계약을 검증하기 위한 Adapter다. 실제 Worker에 넣을 때는
이 파일의 ``run_job`` 호출부를 Supervisor worker에서 호출하면 된다.
"""

from __future__ import annotations

from pathlib import Path
import sys
from collections.abc import Sequence
from typing import Any, Callable

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

try:
    from .chatbot_agent import AgentContext, ChatbotAgent  # type: ignore[import-not-found]
    from .chatbot_agent_schema import ChatbotRequest, ChatbotResponse  # type: ignore[import-not-found]
    from .review_jobs import normalize_job_input  # type: ignore[import-not-found]
    from .suggestion_info import skipped_info  # type: ignore[import-not-found]
except ImportError:
    from src.supervisor.chatbot_agent import AgentContext, ChatbotAgent  # noqa: E402
    from src.supervisor.chatbot_agent_schema import ChatbotRequest, ChatbotResponse  # noqa: E402
    from src.supervisor.review_jobs import normalize_job_input  # noqa: E402
    from src.supervisor.suggestion_info import skipped_info  # noqa: E402


CompletionSender = Callable[[str, dict[str, Any]], None]
ProgressSender = Callable[[str, str], None]


def verified_facts(job: Any, facts: Sequence[dict]) -> list[dict[str, str]]:
    """추천 모델에 알려 줄 확인된 기능성. 이 제품의 인정번호·원료와 맞는 사실만 넘기고 출처 기록은 빼고 보낸다."""
    from src.supervisor.retrieval_evidence import matched_fact

    if "APPROVED_FUNCTION" in skipped_info(job):
        return []
    rows = []
    for fact in facts:
        if not matched_fact(job, fact):
            continue
        marks = fact.get("conditions") or []
        row = {"approvedFunction": fact["factText"],
               "ingredient": ", ".join(c.removeprefix("원료명 ") for c in marks if c.startswith("원료명 ")),
               "recognitionNo": job.recognition_no}
        if row not in rows:
            rows.append(row)
    return rows


class ChatbotAdapter:
    """ReviewJob payload와 챗봇 Agent 사이의 변환 계층."""

    def __init__(self, agent: ChatbotAgent) -> None:
        self.agent = agent

    @staticmethod
    def request_from_job(job: Any) -> ChatbotRequest:
        """Pydantic ReviewJob 또는 camelCase dict를 챗봇 요청으로 변환한다."""
        if isinstance(job, dict):
            job = normalize_job_input(job)
            get, product_info = job.get, job.get("additionalProductInfo")
        else:
            get = lambda key, default=None: getattr(job, key, default)  # noqa: E731
            product_info = getattr(job, "additional_product_info", None)  # 가드레일이 검사한 필드만 읽는다
        def first_text(*values: Any, fallback: str) -> str:
            for value in values:
                if isinstance(value, str) and value.strip():
                    return value
            return fallback

        # 가드레일이 검사하지 않는 자유 글 칸(message·citations)은 작업에서 읽지 않는다.
        # previousSuggestions는 백엔드가 보내는 이전 추천 문구(Agent가 만들고 최종 검증을 통과한 문구)라 중복 방지에 그대로 쓴다.
        # skippedInfo는 정해진 정보 코드만 받는다 (suggestion_info.skipped_info).
        message = first_text(
            get("base_copy"),
            get("baseCopy"),
            get("text"),
            fallback="심의 추천 문구를 생성해 주세요.",
        )
        return ChatbotRequest(
            schemaVersion=get("schema_version", get("schemaVersion", "1.0")),
            reviewId=get("review_id", get("reviewId", "")),
            conversationId=get("conversation_id", get("conversationId", get("review_id", get("reviewId", "")))),
            message=message,
            clientMessageId=get("client_message_id", get("clientMessageId", get("run_id", get("runId", "")))),
            userContext=get("user_context", get("userContext", {"userId": "agent", "role": "reviewer"})),
            emphasisPoints=get("emphasis_points", get("emphasisPoints", [])) or [],  # 검증한 필드 (dict는 emphasisPoints)
            baseCopy=get("base_copy", get("baseCopy")),
            previousSuggestions=get("previous_suggestions", get("previousSuggestions", [])) or [],
            skippedInfo=sorted(skipped_info(job)),
            additionalProductInfo=product_info or {},
            productCategory=get("product_category", get("productCategory")),
            mainIngredients=get("main_ingredients", get("mainIngredients", [])) or [],
            legalOpinion=get("legal_opinion", get("legalOpinion")),
        )

    @staticmethod
    def context_from_job(job: Any) -> AgentContext:
        get = (lambda key, default=None: getattr(job, key, default)) if not isinstance(job, dict) else job.get
        report = get("base_report", get("baseReport", {})) or {}
        return AgentContext(
            original_copy=get("text", ""),
            report=report,
            citations=[],
            product_details={label: value for label, value in (
                ("netWeight", get("net_weight", get("netWeight"))), ("shelfLife", get("shelf_life", get("shelfLife")))) if value},
        )

    @staticmethod
    def to_completion(result: ChatbotResponse | dict[str, Any], request: ChatbotRequest) -> dict[str, Any]:
        """Agent 응답을 기존 POST /review-runs/{runId}/completion payload로 변환한다."""
        if isinstance(result, dict):
            return result
        payload = {
            "schemaVersion": request.schema_version,
            "reviewId": request.review_id,
            "runStatus": "SUCCEEDED",
        }
        if result.reply is not None:
            payload["reply"] = result.reply.model_dump(by_alias=True, mode="json")
            return payload
        if result.suggestion is not None:
            suggestion = result.suggestion.model_dump(by_alias=True, mode="json")
            items = suggestion.get("items") or []
            # 구형 백엔드/프론트 호환을 위해 첫 문구를 기존 필드로도 보낸다.
            if suggestion.get("outcome") == "SUGGESTED" and items:
                # 제외 사유가 없는 단일 추천만 예전 형식으로 보낸다.
                # 제외된 후보가 있으면 1개 추천이어도 구조화 결과를 보내야 사유가 보존된다.
                payload["suggestion"] = (
                    {"text": items[0]["text"], "rationale": items[0]["reason"]}
                    if len(items) == 1 and not suggestion.get("excluded") else suggestion
                )
            else:
                payload["suggestion"] = suggestion
            return payload
        return {
            "schemaVersion": request.schema_version,
            "reviewId": request.review_id,
            "runStatus": "FAILED",
            "error": {
                "code": "AGENT_FAILED",
                "message": "Agent가 결과를 만들지 못했습니다.",
                "retryable": True,
            },
        }

    def run_job(
        self,
        job: Any,
        *,
        run_id: str,
        send_completion: CompletionSender | None = None,
        send_progress: ProgressSender | None = None,
        product_facts: Sequence[dict] = (),
    ) -> dict[str, Any]:
        request = self.request_from_job(job)
        context = self.context_from_job(job)
        context.verified_facts = verified_facts(job, product_facts)

        def progress(step: str) -> None:
            if send_progress is not None:
                send_progress(run_id, step)

        try:
            result = self.agent.handle(request, context, run_id=run_id, progress=progress)
            completion = self.to_completion(result, request)
        except Exception as exc:  # noqa: BLE001 - 기존 완료 통지 실패 계약으로 변환
            completion = {
                "schemaVersion": request.schema_version,
                "reviewId": request.review_id,
                "runStatus": "FAILED",
                "error": {
                    "code": "AGENT_FAILED",
                    "message": "추천 문구 생성 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.",
                    "retryable": True,
                },
            }
        if send_completion is not None:
            send_completion(run_id, completion)
        return completion


__all__ = ["ChatbotAdapter"]
