"""RA_SUGGEST: 최신 보고서·최초 보고서·법무 의견으로 추천 문구(suggestion)를 만든다.

판정 경로(fixed_review.evaluate_search)와 따로 둔다. 추천은 새 심의 결과가 아니므로 판정·위반 코드·근거를 만들지 않고,
완료 통지에는 suggestion {outcome, reason, items, neededInfo, excluded}만 담는다.
보내는 추천 문구는 모두 최종 검증(규칙 + 재심의와 같은 검색·판정)을 통과한 것이다 (evaluate_suggestion).
사용자가 [재작성]을 누르면 백엔드가 RA_RECHECK 작업을 따로 만들어 다시 판정한다.

입력 구분 (연동 문서 3장)
- job.text: 처음 제출한 원문
- job.base_report.reviewedText: 최신 보고서가 심의한 문구 (재심의 뒤에는 원문이 아니라 직전 추천 문구)
- job.initial_report: 최신이 v2 이상일 때만 오는 최초 AI 심의 보고서(v1)
- job.legal_opinion: 최신 보고서에 대한 법무 검토 의견
"""

import json
import logging
import os
import re
import time
from collections.abc import Callable, Sequence
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from fvsrc.guardrail.output_privacy import (OutputPrivacyError, copy_claims_approval, contains_sensitive_output,
                                          recommendation_explanation, without_approval_claim)

from .fixed_review import FAILURES, InvalidModelOutput, ModelUnavailable, failure, relax_text_pattern
from .model_http import chat_payload
from .report_basis import model_reason
from .review_checks import LAW_VALIDITY_UNKNOWN, RATIONALE_DECISION_CONFLICT, needed_info
from .review_jobs import ReviewJob, Text
from .suggestion_info import (LEGAL_OPINION_PROMPT, DUPLICATE_REASON, INTAKE_INGREDIENT_REASON, NEEDED_INFO,
                              NEEDS_INFO_AFTER_CHECK, ExclusionLog, ProductSourceUnavailable, official_ingredient_keys,
                              run_final_check, skipped_info, unverified_product, REASONS)


logger = logging.getLogger(__name__)


class SuggestionOutput(BaseModel):
    """추천 모델의 구조화 출력. 판정 필드(decision·violationCode 등)는 받지 않는다."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    class Item(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        text: Text
        rationale: Text

    items: list[Item] = Field(default_factory=list, min_length=1, max_length=3)
    text: Text | None = None
    rationale: Text | None = None

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_output(cls, value):
        if isinstance(value, dict) and not value.get("items") and value.get("text") and value.get("rationale"):
            value = dict(value)
            value["items"] = [{"text": value["text"], "rationale": value["rationale"]}]
        return value


# suggest(job)으로 처음 부르고, 같은 문구가 나오면 suggest(job, avoid=(거절한 문구,))로 한 번 더 부른다
Suggester = Callable[..., SuggestionOutput]
# 추천 문구를 미리 심의한다: (RA_SUGGEST 작업, 추천 문구) → 검색·판정 완료 통지 본문(runStatus, report 또는 error)
SuggestionCheck = Callable[[ReviewJob, str], dict]
# 추천 문구 최종 검사 (규칙): (작업, 추천 문구) → 걸린 문제 목록. 비어 있으면 통과. 형식은 suggestion_info 참고
FinalCheck = Callable[[ReviewJob, str], Sequence[Any]]
CHECK_BUDGET_SECONDS = 90  # 이 시간이 지나면 다시 만들지 않는다 (백엔드 실행 제한 180초 안에 끝내기 위해)

SUGGEST_SYSTEM_PROMPT = (
    "서로 다른 대안 문구를 3개 작성하세요. items 배열을 사용하는 JSON 형식 "
    "{\"items\":[{\"text\":\"...\",\"rationale\":\"...\"}]}으로 반환하세요. "
    "식품 광고 문구의 대안 문구를 정확히 3개 작성하세요. 각 문구와 변경 이유를 items 배열로 반환하세요. latestReport는 가장 최근 심의 보고서이고, "
    "그 reviewedText가 직전에 심의한 문구입니다. originalText는 처음 제출한 원문입니다. "
    "initialReport(최초 심의 보고서)와 legalOpinion(법무 검토 의견)이 있으면 함께 반영하세요. "
    "보고서와 의견에서 지적된 표현은 다시 쓰지 말고, 제품명·제품 분류·게시 채널의 맥락은 유지하세요. "
    "일반식품에는 건강·피부·혈당 등 신체 기능에 도움을 준다는 표현을 쓰지 마세요. "
    "text는 latestReport.reviewedText, originalText와 다른 새 문구여야 합니다. "
    "rejectedTexts가 있으면 그 문구들도 그대로 다시 쓰지 마세요. "
    "문구가 적합하다고 판정하거나 단정하지 마세요. 적합 여부는 사용자가 확인한 뒤 별도 재심의에서 판정합니다. "
    "text와 rationale은 모두 한국어로만 쓰세요. 한자·중국어 문자를 사용하지 마세요. "
    "text에는 대안 문구만 쓰세요. rationale은 바꾼 이유를 짧은 한 문장으로 쓰고, 원문이나 보고서 문장을 인용하지 마세요. "
    + LEGAL_OPINION_PROMPT
)
# 사용자가 [이 내용 빼고 추천받기]로 뺀 정보가 있을 때만 덧붙인다 (평소 프롬프트는 바꾸지 않는다)
SKIPPED_INFO_PROMPT = (
    " skippedInfo가 있으면 사용자가 그 정보 없이 추천받기로 한 것입니다. "
    "해당 정보가 있어야 하는 주장(원산지·제조 방식, 함량·용량, 섭취량, 인정 기능성 등)은 쓰지 마세요."
)
MAX_TOKENS = 1024


def _report_for_prompt(report: dict[str, Any] | None) -> dict | None:
    """보고서에서 추천에 필요한 항목만 남긴다 (법령 원문·추적 ID는 빼서 프롬프트를 짧게 둔다)."""
    if report is None:
        return None
    findings = [
        {
            "text": item.get("text"),
            "decision": item.get("decision"),
            "rationale": model_reason(item.get("rationale")),
            "violationCode": item.get("violationCode"),
            "sources": [
                " ".join(str(source[key]) for key in ("title", "reference") if source.get(key))
                for source in item.get("sources") or [] if isinstance(source, dict)
            ],
            "alternativeText": item.get("alternativeText"),
        }
        for item in report.get("findings") or [] if isinstance(item, dict)
    ]
    return {
        "version": report.get("version"),
        "stage": report.get("stage"),
        "reviewedText": report.get("reviewedText"),
        "decision": report.get("decision"),
        "summary": report.get("summary"),
        "improvementNote": report.get("improvementNote"),
        "findings": findings,
    }


def suggest_messages(job: ReviewJob, avoid: Sequence[str] = ()) -> list[dict]:
    """추천 모델에 보내는 messages. 판정 프롬프트(fixed_review.model_messages)와 다르다.

    avoid: 직전 시도에서 직전 심의 문구·원문과 같아 거절한 추천 문구. 있을 때만 rejectedTexts로 넣는다.
    """
    skipped = sorted(skipped_info(job))
    base_report, initial_report = job.base_report, job.initial_report
    if skipped:
        # 뺀 정보가 앞선 추천 문구를 타고 다시 모델에 들어가지 않게, 모델에 보내는 사본만 거른다 (기록은 그대로 둔다)
        avoid = [text for text in avoid if not mentions_unconfirmed(job, text)]
        base_report = model_report(job, base_report)
        initial_report = model_report(job, initial_report)
    request = {
        "title": job.title,
        "productCategory": job.product_category,
        "channel": job.channel,
        "mainIngredients": job.main_ingredients,
        "originalText": job.text,
        "latestReport": _report_for_prompt(base_report),
        "initialReport": _report_for_prompt(initial_report),
        "legalOpinion": job.legal_opinion,
        "emphasisPoints": job.emphasis_points or [],  # 접수 검증을 지난 허용값만 보낸다
        "baseCopy": getattr(job, "base_copy", getattr(job, "baseCopy", None)),
        "additionalProductInfo": job.additional_product_info or {},  # 가드레일이 검사한 그 필드만 보낸다
    }
    if avoid:
        request["rejectedTexts"] = list(avoid)
    if skipped:
        request["skippedInfo"] = [{"code": code, "label": NEEDED_INFO[code][0]} for code in skipped]
    return [
        {"role": "system", "content": SUGGEST_SYSTEM_PROMPT + (SKIPPED_INFO_PROMPT if skipped else "")},
        {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
    ]


def mentions_unconfirmed(job, text: str) -> bool:
    """이번 요청의 제품 정보(뺀 정보 제외)에 없는 낱말이 든 문구인지. 뺀 정보가 있는 요청의 모델 입력을 거를 때만 쓴다."""
    from fvsrc.guardrail.grounding import ungrounded_terms

    skipped = skipped_info(job)
    info = [v for k, v in (getattr(job, "additional_product_info", None) or {}).items() if k not in skipped]
    return bool(ungrounded_terms(text, [getattr(job, "title", None), *(job.main_ingredients or []), *info],
                                 health_functional=job.product_category == "HEALTH_FUNCTIONAL_FOOD"))


def model_report(job, report):
    """뺀 정보가 있는 요청에서 모델에 보낼 보고서 사본. 추천·수정 문구를 재심의한 보고서가 확인되지 않은 낱말을 담으면
    판정만 남기고 문구와 설명은 보내지 않는다. 최초 심의 보고서(접수 원문)는 그대로 보낸다."""
    if (not isinstance(report, dict) or report.get("stage") != "RA_RECHECK"
            or not mentions_unconfirmed(job, report.get("reviewedText") or "")):
        return report
    return {key: report.get(key) for key in ("version", "stage", "decision")}


def suggestion_schema() -> dict:
    """vLLM 구조화 출력용 스키마. Text의 pattern은 판정 스키마와 같은 이유로 minLength 1로 바꾼다."""
    return relax_text_pattern(SuggestionOutput.model_json_schema())


def suggest_with_http(client: httpx.Client, base_url: str, model: str, job: ReviewJob, api_key: str = "",
                      avoid: Sequence[str] = ()) -> SuggestionOutput:
    """OpenAI 호환 /chat/completions로 추천 문구를 만든다. 호출 오류는 httpx 예외, 출력 오류는 InvalidModelOutput."""
    response = client.post(
        f"{base_url.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
        json=chat_payload(base_url, model, suggest_messages(job, avoid), suggestion_schema(), "ad_suggestion", MAX_TOKENS),
    )
    response.raise_for_status()
    try:
        choice = response.json()["choices"][0]
        if choice["finish_reason"] != "stop":
            raise InvalidModelOutput
        return SuggestionOutput.model_validate_json(choice["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError, ValidationError) as exc:
        raise InvalidModelOutput from exc


def _same_text(a: str | None, b: str | None) -> bool:
    return a is not None and b is not None and " ".join(a.split()) == " ".join(b.split())


def _repeats_input(job: ReviewJob, text: str) -> bool:
    return _same_text(text, job.base_report["reviewedText"]) or _same_text(text, job.text)


def _fail(job: ReviewJob, code: str, reason: str) -> dict:
    logger.warning("추천 실패 runId=%s code=%s 원인=%s", job.run_id, code, reason)
    return {"schemaVersion": job.schema_version, "reviewId": job.review_id, "runStatus": "FAILED", "error": failure(code)}


MAX_ATTEMPTS = 2  # 처음 생성 포함 최대 생성 횟수 (팀 결정 2026-12-18)
CONFLICT_REASON = "검증 판정과 이유가 서로 달라 확인하지 못한 문구가 있습니다."
UNKNOWN_LAW_REASON = "시행 여부를 확인하지 못한 법령을 근거로 한 문구가 있어 법무 검토가 필요합니다."
# 추천 문구 검증 결과가 이 코드면 검색·모델 장애다. 추천 결과가 아니라 기존 실패 통지로 보낸다
SYSTEM_FAILURES = ("SEARCH_FAILED", "MODEL_FAILED", "INVALID_MODEL_OUTPUT", "INTERNAL_ERROR", "INVALID_INPUT")

def _identity(job: ReviewJob) -> dict:
    return {"schemaVersion": job.schema_version, "reviewId": job.review_id, "runStatus": "SUCCEEDED"}


def _suggested(job: ReviewJob, output: SuggestionOutput, excluded: list[str] | None = None) -> dict:
    items = [{"text": item.text, "reason": item.rationale} for item in output.items]
    reason = items[0]["reason"]
    if len(items) < 3:
        reason = (
            f"추천 문구를 3개 생성하려 했지만, 최종 검증을 통과한 문구가 {len(items)}개뿐이어서 "
            "검증을 통과한 문구만 제공합니다. "
            + reason
        )
    return {**_identity(job), "suggestion": {
        "outcome": "SUGGESTED", "reason": reason, "items": items,
        "neededInfo": [], "excluded": [{"reason": without_approval_claim(reason)} for reason in (excluded or [])]}}


def _excluded_reason(report: dict) -> str:
    """검증 보고서의 상세 판정 대신 화면에 쓸 짧은 제외 사유를 만든다."""
    details = " ".join(str(value) for finding in report.get("findings") or []
                       if isinstance(finding, dict)
                       for value in (finding.get("text"), model_reason(finding.get("rationale"))) if value)
    details = f"{details} {report.get('summary') or ''}"
    if any(word in details for word in ("혈당", "효능", "기능성", "건강", "체질", "피부")):
        return "효능으로 읽힐 수 있는 표현이 있습니다."
    if any(word in details for word in ("질병", "치료", "예방", "의약")):
        return "질병의 예방·치료로 읽힐 수 있는 표현이 있습니다."
    if any(word in details for word in ("원료", "성분", "함량", "제조", "확인되지")):
        return "확인되지 않은 제품 정보가 있습니다."
    return "심의 기준에 맞지 않는 표현이 있습니다."


def _needs_info(job: ReviewJob, missing: list[dict]) -> dict:
    logger.info("추천 정보 부족 runId=%s 필요=%s", job.run_id, [item["code"] for item in missing])
    return {**_identity(job), "suggestion": {
        "outcome": "NEEDS_INFO", "reason": "제품 정보가 부족해 추천 문구를 만들지 않았습니다. 필요한 정보를 입력해 주세요.",
        "items": [], "neededInfo": missing, "excluded": []}}


def _needs_info_after_check(job: ReviewJob, missing: list[dict]) -> dict:
    logger.info("추천 정보 부족 runId=%s 항목=%s (최종 검사 뒤)", job.run_id, [item["code"] for item in missing])
    return {**_identity(job), "suggestion": {
        "outcome": "NEEDS_INFO", "reason": NEEDS_INFO_AFTER_CHECK, "items": [], "neededInfo": missing, "excluded": []}}


def _unsafe(job: ReviewJob, excluded: list[str]) -> dict:
    logger.info("추천 문구 없음 runId=%s 제외=%d건", job.run_id, len(excluded))
    return {**_identity(job), "suggestion": {
        "outcome": "SUGGESTION_UNSAFE",
        "reason": (INTAKE_INGREDIENT_REASON if INTAKE_INGREDIENT_REASON in excluded
                   else "검증을 통과한 추천 문구가 없습니다. 지적된 표현을 직접 고치거나 법무 검토를 요청해 주세요."),
        "items": [], "neededInfo": [], "excluded": [{"reason": without_approval_claim(reason)} for reason in excluded]}}


def _rule_violation(text: str) -> tuple[str, ...]:
    """추천 문구 자체의 보안 규칙 위반 (민감정보 입력 유도·탈취 요청·판정 조작 지시). 없으면 빈 튜플."""
    from fvsrc.guardrail.input_rail import check_input

    result = check_input(text)
    rules = () if result.action == "PASS" else result.rules
    return (*rules, "APPROVAL_CLAIM") if copy_claims_approval(text) else rules


_GENERAL_FOOD_FUNCTION_CLAIM = re.compile(
    r"(?:건강|피부|혈당|혈압|면역|체질|피로|소화|체중|수면|관절|기억력|혈행|장\s*건강|생활\s*습관)"
    r".{0,32}(?:도움|유지|개선|증진|강화|회복|효과|효능|관리)"
)
_GENERAL_FOOD_PURPOSE_CLAIM = re.compile(r"(?:건강한\s*)?(?:피부|혈당|혈압|면역|체질|관절|장\s*건강).{0,16}위한")


def final_check_enabled() -> bool:
    return os.environ.get("AGENT_SUGGEST_FINAL_CHECK", "off").strip().lower() == "rules"


def candidate_exclusion_reason(job: ReviewJob, text: str, product_facts: Sequence[dict] = (), *,
                               final_check: bool = True) -> str | None:
    """재심의 모델이 놓쳐도 일반식품의 명백한 기능성 암시 문구는 추천에서 제외한다.

    AGENT_SUGGEST_FINAL_CHECK=rules면 확인할 근거가 없는 주장이 든 문구도 재심의 전에 제외한다 (기본 off).
    product_facts: 판정 경로가 CONFIRMED로 확인한 제품 사실 (retrieval_evidence.confirmed_product_facts).
    final_check=False면 규칙 최종 검사는 하지 않는다. 추천 경로는 최종 검사를 따로 돌려(default_final_check)
    걸린 규칙으로 NEEDS_INFO 여부까지 판단한다 (suggestion_info).
    """
    if job.product_category != "HEALTH_FUNCTIONAL_FOOD" and (
        _GENERAL_FOOD_FUNCTION_CLAIM.search(text) or _GENERAL_FOOD_PURPOSE_CLAIM.search(text)
    ):
        return "효능으로 읽힐 수 있는 표현이 있습니다."
    if not final_check or not final_check_enabled():
        return None
    return _final_check_reason(job, text, product_facts)


def final_check_rules(job: ReviewJob, text: str, product_facts: Sequence[dict] = ()) -> tuple[str, ...]:
    """규칙 최종 검사에 걸린 규칙 이름. 광고 원문·직전 심의 문구·법무 의견은 근거로 넘기지 않는다.

    다른 규칙에 하나도 걸리지 않은 문구만 마지막으로 주장 자리의 명사를 제품 정보와 대조한다 (grounding, CP47).
    먼저 걸린 규칙의 사유와 NEEDS_INFO 판단은 그대로 둔다.
    """
    from fvsrc.guardrail.grounding import claim_terms, has_new_multiplier
    from fvsrc.guardrail.suggestion_check import check_suggestion

    skipped = skipped_info(job)
    info = {k: v for k, v in (job.additional_product_info or {}).items() if k not in skipped}  # 가드레일이 검사한 사본
    hff = job.product_category == "HEALTH_FUNCTIONAL_FOOD"
    facts = [job.title, *job.main_ingredients, *info.values()]
    confirmed = product_facts if hff else ()
    rules = check_suggestion(
        text, product_info=[job.title, *job.main_ingredients, job.recognition_no, *info.values()],
        names=[job.title, *job.main_ingredients], confirmed_facts=confirmed, health_functional=hff,
        ingredient_names=official_ingredient_keys())
    if rules:
        return rules
    facts += [value for fact in confirmed for value in (fact.get("factText"), *(fact.get("conditions") or []))]
    if has_new_multiplier(text, [v for v in facts if v]):
        return ("ABSOLUTE",)
    if terms := claim_terms(text, facts, names=[job.title, *job.main_ingredients], health_functional=hff):
        logger.info("추천 근거 대조 제외 runId=%s 낱말 수=%d", job.run_id, len(terms))  # 낱말은 남기지 않는다
        return ("UNGROUNDED_TERM",)
    return ()


def default_final_check(product_facts: Sequence[dict] = ()) -> FinalCheck | None:
    """AGENT_SUGGEST_FINAL_CHECK=rules면 규칙 최종 검사 함수 (작업, 문구 → 걸린 규칙). 꺼져 있으면 None."""
    if not final_check_enabled():
        return None

    def check(job: ReviewJob, text: str) -> tuple[str, ...]:
        rules = final_check_rules(job, text, product_facts)
        if rules:
            logger.info("추천 최종 검사 제외 runId=%s 규칙=%s", job.run_id, list(rules))
        return rules
    return check


def _final_check_reason(job: ReviewJob, text: str, product_facts: Sequence[dict]) -> str | None:
    """규칙 최종 검사에 걸리면 화면에 쓸 제외 사유."""
    rules = final_check_rules(job, text, product_facts)
    if not rules:
        return None
    logger.info("추천 최종 검사 제외 runId=%s 규칙=%s", job.run_id, list(rules))
    if "DISEASE" in rules:
        return "질병의 예방·치료로 읽힐 수 있는 표현이 있습니다."
    if "NEW_FUNCTION" in rules:
        return "효능으로 읽힐 수 있는 표현이 있습니다."
    if "ABSOLUTE" in rules:
        return "최고·1위·보장 같은 단정 표현이 있습니다."
    if "UNVERIFIED" in rules or "NEW_PROOF" in rules:
        return "별도 증빙이 필요한 표현이 있습니다."
    if "UNGROUNDED_TERM" in rules:
        return REASONS["UNGROUNDED_TERM"]
    return "확인되지 않은 제품 정보가 있습니다."


def _has_chinese_or_hanja(text: str) -> bool:
    """한국어 문장에 섞인 중국어/한자 유니코드 문자를 탐지한다."""
    return any("\u3400" <= char <= "\u4dbf" or "\u4e00" <= char <= "\u9fff" for char in text)


def _output_text(output: SuggestionOutput) -> str:
    return output.items[0].text


def _held_reason(report: dict) -> str | None:
    """검증 판정이 적합이어도 추천으로 보내지 않는 사유. 없으면 None.

    - 판정과 이유가 반대: 확인하지 못한 문구
    - 시행 상태 미확인 법령을 인용(LAW_VALIDITY_UNKNOWN): 안전이 확정된 것처럼 내보내지 않는다 (팀 결정 2026-12-23)
    판정이 인용하지 않은 UNKNOWN 법령에 기대는지는 판별하지 않는다 (팀 협의 사항).
    """
    rules = {flag.get("rule") for flag in report.get("legalCheckFlags") or []}
    if RATIONALE_DECISION_CONFLICT in rules:
        return CONFLICT_REASON
    return UNKNOWN_LAW_REASON if LAW_VALIDITY_UNKNOWN in rules else None


def evaluate_suggestion(job: ReviewJob, suggest: Suggester, check: SuggestionCheck | None = None,
                        max_attempts: int = MAX_ATTEMPTS, product_facts: Sequence[dict] = (),
                        final_check: FinalCheck | None = None) -> dict:
    """RA_SUGGEST 작업 하나로 완료 통지 본문을 만든다.

    사용자에게 보내는 추천 문구는 반드시 최종 검증을 통과한 것이다 (검증 실패·오류·미검증 문구는 보내지 않는다).
    1. 제품 사실이 부족하면 모델을 부르지 않고 NEEDS_INFO
    2. 추천 문구를 만들고(처음 생성 포함 최대 max_attempts번, 팀 결정 2) 문구마다
       규칙 검증(직전 문구·원문 반복, 보안 규칙) → 모델 검증(check: 재심의와 같은 검색·판정, 외부 API 없는 검색)
    3. 통과한 문구가 나오면 SUGGESTED. 끝까지 없으면 SUGGESTION_UNSAFE (제외 사유만, 문구는 보내지 않는다)
       단, 모든 후보가 최종 검사(final_check)에서 필요한 제품 정보의 누락만으로 빠졌으면 NEEDS_INFO (suggestion_info)
    4. 추천 모델·검색·판정 장애는 기존 실패 통지 (MODEL_FAILED·SEARCH_FAILED 등)
    부적합으로 판정된 문구는 그 판정 보고서를 latestReport로 넣어 다시 만든다.
    """
    started = time.monotonic()
    if job.stage != "RA_SUGGEST":
        raise ValueError(f"RA_SUGGEST 작업이 아닙니다: {job.stage}")
    base = job.base_report
    if not isinstance(base, dict) or not isinstance(base.get("reviewedText"), str) or not base["reviewedText"].strip():
        # 백엔드는 RA_SUGGEST에 최신 보고서를 항상 보낸다. 없으면 무엇을 고칠지 알 수 없으므로 모델을 부르지 않는다
        return _fail(job, "INTERNAL_ERROR", "RA_SUGGEST 작업에 baseReport.reviewedText가 없음")
    if check is None:
        # 검증기 없이 만든 문구는 보낼 수 없으므로 모델도 부르지 않는다 (검색기를 준비하지 못한 환경 등)
        return _fail(job, "INTERNAL_ERROR", "추천 문구 최종 검증기가 없음 (미검증 문구는 보내지 않는다)")
    if missing := needed_info(job):
        return _needs_info(job, missing)
    try:
        unverified_product(job)  # 공식 자료를 읽지 못하면 모델을 부르기 전에 장애로 알린다
    except ProductSourceUnavailable:
        return _fail(job, "INTERNAL_ERROR", "공식 제품 자료를 읽지 못해 추천 문구를 확인하지 못했습니다.")

    attempts = max(1, min(max_attempts, MAX_ATTEMPTS))
    tried: list[str] = []
    excluded: list[str] = []
    accepted: list[SuggestionOutput.Item] = []
    log = ExclusionLog(job.product_category, skipped_info(job))
    final_check = final_check or default_final_check(product_facts)
    hff_facts = product_facts if job.product_category == "HEALTH_FUNCTIONAL_FOOD" else ()
    checked_any = False
    current = job
    for attempt in range(1, attempts + 1):
        if attempt > 1 and time.monotonic() - started > CHECK_BUDGET_SECONDS:
            logger.info("추천 재생성 중단 runId=%s 원인=시간 상한", job.run_id)
            break
        try:
            output = suggest(current, avoid=tuple(tried)) if tried else suggest(current)
        except ModelUnavailable:
            return _fail(job, "MODEL_FAILED", "추천 모델이 설정되지 않았습니다. 관리자에게 문의해 주세요.")
        except (httpx.HTTPError, httpx.InvalidURL):
            return _fail(job, "MODEL_FAILED", "추천 모델 호출에 실패했습니다. 잠시 후 다시 시도해 주세요.")
        except InvalidModelOutput:
            return _fail(job, "INVALID_MODEL_OUTPUT", "추천 결과를 읽을 수 없거나 text·rationale 형식이 아님")

        # 직접 주입되는 Suggester도 HTTP 모델과 동일하게 출력 형식을 지켜야 한다.
        # legacy text만 있거나 rationale이 빠진 경우 items가 비어 있을 수 있다.
        if not output.items:
            return _fail(job, "INVALID_MODEL_OUTPUT", "추천 결과에 text와 rationale이 모두 있는 문구가 없습니다")

        safe_items = []
        try:
            for item in output.items:
                if contains_sensitive_output(item.text, prompt=SUGGEST_SYSTEM_PROMPT):
                    excluded.append("추천 문구에 민감정보가 포함되어 있습니다.")
                    checked_any = True
                    continue
                safe_items.append(item.model_copy(update={
                    "rationale": recommendation_explanation(item.rationale, prompt=SUGGEST_SYSTEM_PROMPT)}))
        except OutputPrivacyError:
            return _fail(job, "INVALID_MODEL_OUTPUT", "추천 응답 개인정보 보호 검사 실패")
        if not safe_items:
            continue
        output = output.model_copy(update={"items": safe_items})

        # items가 여러 개이면 각 문구를 기존 재심의 검증 흐름으로 개별 검증한다.
        # 검증을 통과한 문구만 반환하므로 2·3번째 문구가 미검증 상태로 노출되지 않는다.
        if len(output.items) > 1:
            verified_items = []
            rejected_report = None
            rejected_text = None
            for item in output.items:
                item_text = item.text
                if any(_same_text(item_text, kept.text) for kept in accepted):
                    # 추가 추천을 요청했을 때 이미 채택한 문구를 다시 받았다면 새 탈락 건이 아니다.
                    continue
                if _has_chinese_or_hanja(item_text) or _has_chinese_or_hanja(item.rationale):
                    excluded.append("추천 문구에 한자 또는 중국어가 포함되어 있습니다.")
                    checked_any = True
                    continue
                if (_repeats_input(job, item_text)
                        or any(_same_text(item_text, text) for text in tried)
                        or _rule_violation(item_text)):
                    excluded.append("이전 문구와 같거나 사용할 수 없는 표현이 있습니다.")
                    continue
                tried.append(item_text)
                if reason := candidate_exclusion_reason(job, item_text, product_facts, final_check=False):
                    excluded.append(reason)
                    checked_any = True
                    continue
                if problems := run_final_check(final_check, job, item_text, hff_facts):
                    excluded.append(log.final_check(problems))
                    checked_any = True
                    continue
                try:
                    item_result = check(job, item_text)
                except Exception as exc:  # noqa: BLE001
                    return _fail(job, "INTERNAL_ERROR", f"추천 문구 검증 중 오류 {type(exc).__name__}")
                item_report = item_result.get("report") if item_result.get("runStatus") == "SUCCEEDED" else None
                if item_report is None:
                    code = (item_result.get("error") or {}).get("code") or "INTERNAL_ERROR"
                    if code in SYSTEM_FAILURES:
                        return _fail(job, code if code in FAILURES else "INTERNAL_ERROR",
                                     f"추천 문구 검증 실패 code={code}")
                    excluded.append("검증 근거를 확인하지 못한 문구가 있습니다.")
                    continue
                if item_report.get("decision") == "SUITABLE":
                    if reason := _held_reason(item_report):
                        excluded.append(reason)
                    else:
                        verified_items.append(item)
                else:
                    rejected_report = item_report
                    rejected_text = item_text
                    excluded.append(_excluded_reason(item_report))

            if verified_items:
                accepted.extend(verified_items)
                checked_any = True
                if len(accepted) >= 2:
                    return _suggested(job, SuggestionOutput(items=accepted[:3]), excluded)
            if rejected_report is not None:
                checked_any = True
                current = job.model_copy(update={"base_report": {
                    **rejected_report, "stage": "RA_RECHECK",
                    "reviewedText": rejected_text, "version": base.get("version")}})
                continue
            checked_any = True
            continue

        candidate_text = _output_text(output)
        if any(_same_text(candidate_text, kept.text) for kept in accepted):
            continue
        if _has_chinese_or_hanja(candidate_text) or _has_chinese_or_hanja(output.items[0].rationale):
            excluded.append("추천 문구에 한자 또는 중국어가 포함되어 있습니다.")
            checked_any = True
            continue
        if _repeats_input(job, candidate_text) or any(_same_text(candidate_text, text) for text in tried):
            # 재심의한 문구나 앞서 거절한 문구를 그대로 다시 내놓은 것은 추천이 아니다
            logger.info("추천 제외 runId=%s 시도=%d 원인=직전 심의 문구·원문·이전 후보와 같음", job.run_id, attempt)
            tried.append(candidate_text)
            excluded.append(DUPLICATE_REASON)
            continue
        tried.append(candidate_text)

        if reason := candidate_exclusion_reason(job, candidate_text, product_facts, final_check=False):
            excluded.append(reason)
            checked_any = True
            continue

        if rules := _rule_violation(candidate_text):
            logger.info("추천 제외 runId=%s 시도=%d 원인=보안 규칙 %s", job.run_id, attempt, list(rules))
            excluded.append(f"추천 문구 {attempt}에 허용되지 않는 요청이나 지시가 들어 있어 제외했습니다.")
            checked_any = True
            continue

        try:
            problems = run_final_check(final_check, job, candidate_text, hff_facts)
        except Exception as exc:  # noqa: BLE001 - 검사하지 못한 문구는 보내지 않는다 (CP49)
            logger.warning("추천 최종 검사 오류 runId=%s 시도=%d 원인=%s", job.run_id, attempt, type(exc).__name__)
            return _fail(job, "INTERNAL_ERROR", f"추천 문구 최종 검사 중 오류 {type(exc).__name__}")
        if problems:
            excluded.append(log.final_check(problems))
            checked_any = True
            continue

        try:
            result = check(job, candidate_text)
        except Exception as exc:  # noqa: BLE001 - 검증하지 못한 문구는 보내지 않는다
            logger.warning("추천 검증 오류 runId=%s 시도=%d 원인=%s", job.run_id, attempt, type(exc).__name__)
            return _fail(job, "INTERNAL_ERROR", f"추천 문구 검증 중 오류 {type(exc).__name__}")
        report = result.get("report") if result.get("runStatus") == "SUCCEEDED" else None
        if report is None:
            code = (result.get("error") or {}).get("code") or "INTERNAL_ERROR"
            if code in SYSTEM_FAILURES:
                return _fail(job, code if code in FAILURES else "INTERNAL_ERROR", f"추천 문구 검증 실패 code={code}")
            # NO_EVIDENCE 등: 판정 근거를 찾지 못해 검증하지 못한 문구. 보내지 않는다
            logger.info("추천 제외 runId=%s 시도=%d 원인=검증 불가 code=%s", job.run_id, attempt, code)
            excluded.append(f"추천 문구 {attempt}는 판정 근거를 찾지 못해 검증하지 못했습니다.")
            checked_any = True
            continue
        checked_any = True
        decision = report.get("decision")
        logger.info("추천 검증 runId=%s 시도=%d 판정=%s", job.run_id, attempt, decision)
        if decision == "SUITABLE":
            if reason := _held_reason(report):
                excluded.append(reason)
                continue
            accepted.extend(output.items)
            if len(accepted) >= 2:
                return _suggested(job, SuggestionOutput(items=accepted[:3]), excluded)
            continue
        excluded.append(_excluded_reason(report))
        current = job.model_copy(update={"base_report": {
            **report, "stage": "RA_RECHECK", "reviewedText": candidate_text, "version": base.get("version")}})

    if accepted:
        return _suggested(job, SuggestionOutput(items=accepted[:3]), excluded)
    if not checked_any:
        # 만든 문구가 모두 직전 심의 문구·원문과 같았다 (모델 출력 문제)
        return _fail(job, "INVALID_MODEL_OUTPUT", "추천 문구가 직전 심의 문구 또는 원문과 같음 (재시도 후)")
    if missing := log.needed_info(len([reason for reason in excluded if reason != DUPLICATE_REASON])):
        return _needs_info_after_check(job, missing)
    return _unsafe(job, excluded or ["검증 시간 안에 추천 문구를 확인하지 못했습니다."])
