"""광고 심의 챗봇 Agent 독립 스키마."""
import json
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator
from pydantic.alias_generators import to_camel

class SchemaModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")

Intent = Literal["EXPLAIN_RESULT", "REWRITE_COPY", "REQUEST_INFO", "REQUEST_RECHECK", "OUT_OF_SCOPE"]
Decision = Literal["SUITABLE", "UNSUITABLE"]
SuggestionStatus = Literal["PENDING", "RECHECKED", "DISMISSED", "FAILED", "NEEDS_INFO"]
Outcome = Literal["SUGGESTED", "NEEDS_INFO", "SUGGESTION_UNSAFE", "FAILED"]
NeedCode = Literal["MAIN_INGREDIENT", "APPROVED_FUNCTION", "PRODUCT_FEATURE", "INTAKE_METHOD", "ORIGIN_MANUFACTURING"]

class UserContext(SchemaModel):
    user_id: str = Field(min_length=1, max_length=128)
    role: Literal["reviewer", "admin", "legal"]

class ChatbotRequest(SchemaModel):
    schema_version: Literal["1.0"]
    review_id: str = Field(min_length=1)
    conversation_id: str = Field(min_length=1)
    message: str = Field(min_length=1)
    client_message_id: str = Field(min_length=1)
    user_context: UserContext
    emphasis_points: list[str] = Field(default_factory=list)
    base_copy: str | None = None
    previous_suggestions: list[str] = Field(default_factory=list)
    skipped_info: list[str] = Field(default_factory=list)  # [이 내용 빼고 추천받기]로 뺀 정보 코드
    additional_product_info: dict[str, str] = Field(default_factory=dict)
    product_category: str | None = None
    main_ingredients: list[str] = Field(default_factory=list)
    legal_opinion: str | None = None

class Citation(SchemaModel):
    evidence_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    reference: str = Field(min_length=1)

class ReviewSnapshot(SchemaModel):
    report_version: int = Field(ge=1)
    decision: Decision
    violation_codes: list[str] = Field(default_factory=list)
    report_version_source: Literal["BACKEND"] = "BACKEND"

class NeedsInfo(SchemaModel):
    code: NeedCode
    label: str = Field(min_length=1)
    reason: str = Field(min_length=1)

class SuggestionItem(SchemaModel):
    text: str = Field(min_length=1)
    reason: str = Field(min_length=1)

class ExcludedSuggestion(SchemaModel):
    reason: str = Field(min_length=1)

class SuggestionResult(SchemaModel):
    outcome: Outcome
    reason: str = Field(min_length=1)
    needed_info: list[NeedsInfo] = Field(default_factory=list, alias="neededInfo")
    items: list[SuggestionItem] = Field(default_factory=list, max_length=3)
    excluded: list[ExcludedSuggestion] = Field(default_factory=list)

class AllowedAction(SchemaModel):
    action: Literal["RUN_RA", "RECHECK_SUGGESTION", "DISMISS_SUGGESTION"]
    enabled: bool
    reason: str | None = None

class GuardrailReply(SchemaModel):
    type: Literal["REJECTED"]
    reason: Literal["PRIVACY", "HARMFUL"]
    message: str = Field(min_length=1)

class AgentError(SchemaModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    retryable: bool

class FailedRunResponse(SchemaModel):
    schema_version: Literal["1.0"]
    review_id: str = Field(min_length=1)
    run_status: Literal["FAILED"]
    error: AgentError

class ChatbotResponse(SchemaModel):
    schema_version: Literal["1.0"]
    conversation_id: str = Field(min_length=1)
    message_id: str = Field(min_length=1)
    intent: Intent
    answer: str = Field(min_length=1)
    suggestion: SuggestionResult | None = None
    reply: GuardrailReply | None = None
    citations: list[Citation] = Field(default_factory=list)
    review_state: ReviewSnapshot
    allowed_actions: list[AllowedAction] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_contract(self):
        if (self.suggestion is None) == (self.reply is None):
            raise ValueError("exactly one of suggestion or reply is required")
        if self.reply is not None:
            return self
        result = self.suggestion
        if result.outcome == "SUGGESTED" and not 1 <= len(result.items) <= 3:
            raise ValueError("SUGGESTED requires 1 to 3 items")
        if result.outcome == "NEEDS_INFO" and not result.needed_info:
            raise ValueError("NEEDS_INFO requires neededInfo")
        if result.outcome in ("NEEDS_INFO", "SUGGESTION_UNSAFE") and result.items:
            raise ValueError("NEEDS_INFO and SUGGESTION_UNSAFE must not contain items")
        if result.outcome == "SUGGESTION_UNSAFE" and not result.excluded:
            raise ValueError("SUGGESTION_UNSAFE requires excluded reasons")
        if result.outcome == "SUGGESTED" and result.needed_info:
            raise ValueError("SUGGESTED must not contain neededInfo")
        return self

ChatbotAgentResponse = ChatbotResponse | FailedRunResponse

if __name__ == "__main__":
    project_root = Path(__file__).resolve().parents[1]
    output_path = project_root / "data" / "agent_contract" / "chatbot_agent_schema.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(
            {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "title": "Advertising Review Chatbot Agent Contract",
                "request": ChatbotRequest.model_json_schema(),
                "response": TypeAdapter(ChatbotAgentResponse).json_schema(),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"saved: {output_path}")
