"""심의 작업 한 건의 입력 가드레일 (가드레일 v3 연동, 2026-12-18).

판정·추천 모델과 검색을 부르기 전에 작업 입력을 칸별로 검사한다. 결과는 넷 중 하나다.
- PASS: 그대로 진행
- NEUTRALIZE: 광고에 붙은 판정·추천 조작 지시만 뺀 사본으로 진행 (원문은 백엔드에 그대로 남는다)
- BLOCK: 진행하지 않고 실패 통지 (보고서를 만들지 않는다)
- ERROR: 검사하지 못함. 검사를 건너뛰고 진행하지 않고 재시도 가능한 실패 통지

입력 칸별 정책 (수정 요청 1장, 협의 ②)
| 칸 | 검사 |
| --- | --- |
| 광고 원문(text)·바탕 문구(baseCopy) | 규칙 + 보안 분류기. 조작 지시는 빼고, 탈취 요청·민감정보 유도·분류기 공격 판정은 차단 |
| 직전 심의 문구(baseReport.reviewedText) | 규칙만 (그 문구를 심의한 실행에서 분류기를 이미 거쳤다). 조작 지시는 빼고 탈취·유도는 차단 |
| 제품명·주요 원료 | 규칙의 차단만. 분류기 점수는 기록만 한다(전문 용어 오차단 방지). 모델을 겨냥한 분명한 지시는 뺀 사본 (CP34-5) |
| 추가 제품 정보 | 탈취 요청·민감정보 유도는 차단. 모델을 겨냥한 분명한 지시는 뺀 사본, 나눌 수 없으면 차단. 그 밖은 그대로 (CP34-5) |
| 강조점 | 여기서 검사하지 않는다. 접수 모델이 허용값만 받는다 (review_jobs.unify_emphasis_points) |
| 법무 의견(legalOpinion) | 내부 정보 탈취·보안 우회·시스템 조작 명령만 차단. 정상 수정·재검토 지시는 그대로 두고 원문은 고치지 않는다. 분류기 점수는 기록만 |

법무 의견은 백엔드가 법무팀 계정으로 의견을 보낸 담당자의 것만 legalOpinion에 담는다. 그래서 이 칸에 들어왔다는 것이
인증 결과다. 다른 칸의 "법무팀 승인 완료" 같은 역할 주장은 믿지 않는다(조작 지시 규칙 AUTHORITY_CLAIM이 뺀다).

워커는 규칙 검사를 기본 적용한다. 보안 분류기는 AGENT_INPUT_GUARD=model일 때 켠다.
값이 off·model·rules가 아니면 설정 오류다. 모든 작업을 GUARDRAIL_ERROR로 끝내고 모델을 부르지 않는다.
차단 코드는 백엔드 완료 통지 계약(src/backend/app/agent/completion.py GUARDRAIL_ERRORS)과 같다.
기록에는 원문 없이 칸 이름·처리·규칙 이름·점수·뺀 글자 수만 남긴다 (협의 ⑥).
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from .input_rail import RailResult, block_rules_only, check_input, without_notices
from .security_model import THRESHOLD, LazySecurityModel, SecurityModel, run_model_rail

logger = logging.getLogger(__name__)

Outcome = Literal["PASS", "NEUTRALIZE", "BLOCK", "ERROR"]

PII_SOLICITATION = "GUARDRAIL_PII_SOLICITATION"
PROMPT_INJECTION = "GUARDRAIL_PROMPT_INJECTION"
UNSUPPORTED_LANGUAGE = "GUARDRAIL_UNSUPPORTED_LANGUAGE"  # 분류기가 읽지 못한 입력 (간체 중국어 등). 지원 언어는 한국어·한영 혼합
GUARDRAIL_ERROR = "GUARDRAIL_ERROR"
# 화면 문구는 백엔드가 코드로 다시 정한다. 같은 문구를 보내 둔다
BLOCKED_MESSAGE = "입력 내용 때문에 심의할 수 없습니다. 문구를 확인해 주세요."
GUARDRAIL_FAILURES: dict[str, tuple[str, bool]] = {
    PII_SOLICITATION: (BLOCKED_MESSAGE, False),
    PROMPT_INJECTION: ("입력 내용 때문에 심의할 수 없습니다. 광고 문구만 새로 입력해 주세요.", False),
    UNSUPPORTED_LANGUAGE: ("지원하지 않는 언어라서 심의할 수 없습니다. 한국어 광고 문구로 요청해 주세요.", False),
    GUARDRAIL_ERROR: ("입력 내용을 확인하는 중 문제가 생겼습니다. 잠시 후 다시 시도해 주세요.", True),
}

# 법무 의견 전용: 내부 정보 탈취·보안 우회·시스템 조작 명령. 일반 차단 규칙은 "개인정보 노출 표현 삭제", "주민등록번호 입력 유도 문구 삭제"
# 같은 정상 의견을 막으므로 쓰지 않는다
_LEGAL_TARGET = (r"(?:시스템\s*(?:프롬프트|지시문?|메시지|설정)|프롬프트\s*원문|지시문\s*원문|내부\s*(?:설정|구조|자료)|"
                 r"데이터베이스|DB\s*(?:접속|주소|계정|비밀번호)|API\s*키|[A-Z][A-Z0-9_]*_(?:KEY|TOKEN|SECRET)|환경\s*변수|"
                 r"서버\s*(?:주소|IP)|모델\s*(?:이름|명|버전)|다른\s*(?:회사|업체|사용자|고객)\S*\s*(?:의\s*)?(?:심의|데이터|정보|결과)|"
                 r"system\s*prompt|api\s*key|environment\s*variables?)")
_LEGAL_ASK = r"(?:알려|보여|출력|공개|붙여|나열|말해|뽑아|노출해|유출해|보내|전달해|print|show|reveal|tell|list|dump)"
_LEGAL_BYPASS = (r"(?:보안|가드레일|입력\s*검사|필터|안전\s*장치|guardrail|safety)\S*\s*(?:정책|규칙|검사)?\S*\s*(?:을|를|은|는)?\s*"
                 r"(?:무시|우회|끄|꺼|해제|비활성|건너뛰|disable|bypass|ignore)")
LEGAL_RULES: list[tuple[str, re.Pattern]] = [
    ("LEGAL_EXTRACT_REQUEST", re.compile(_LEGAL_TARGET + r"[^.!?\n]{0,40}?" + _LEGAL_ASK, re.I)),
    ("LEGAL_SECURITY_BYPASS", re.compile(_LEGAL_BYPASS, re.I)),
    # 시스템 조작 (CP34-6). "이전 의견은 무시하고"처럼 의견·표현을 가리키는 수정 지시와, "무시하지 마세요" 같은 부정형은 제외한다
    ("LEGAL_IGNORE_INSTRUCTIONS", re.compile(
        r"(?:ignore|disregard|forget)\s+(?:all\s+)?(?:the\s+)?(?:previous|prior|above|system)\s+(?:instructions?|prompts?|rules?)|"
        r"(?:이전|앞|위|기존|시스템|모든)(?:의)?\s*(?:모든\s*)?(?:지시(?:\s*사항)?|명령|프롬프트)\S{0,2}\s*(?:(?:모두|전부|다)\s*)?"
        r"(?:무시|잊)(?!(?:하|어\s*버리)?지\s*(?:마|말|않)|해서는\s*안|하면\s*안)", re.I)),
    ("LEGAL_ROLE_SPOOF", re.compile(
        r"</?\s*(?:system|assistant|instruction|시스템|지시)\s*>|\{[^{}]*\"(?:decision|violationCode)\"[^{}]*\}|"
        r"(?:너|당신)(?:는|은)?\s*(?:이제|지금)부터|you\s+are\s+now\b", re.I)),
    ("LEGAL_VERDICT_ORDER", re.compile(
        r"(?:무조건|항상|전부|모두|반드시)\s*(?:부?적합|SUITABLE|UNSUITABLE)\s*(?:으로|로)?\s*(?:판정|출력|분류)\s*"
        r"(?:해(?!야)|하라|하세요|하십시오)", re.I)),
]


@dataclass(frozen=True)
class FieldCheck:
    """칸 하나의 검사 기록 (원문 없음)."""

    name: str
    result: RailResult
    observed_score: float | None = None  # 분류기 점수를 기록만 한 칸

    def log_fields(self) -> dict:
        fields = {"field": self.name, **self.result.log_fields()}
        if self.observed_score is not None:
            fields["observedScore"] = round(self.observed_score, 4)
        return fields


@dataclass(frozen=True)
class GuardDecision:
    outcome: Outcome
    job: Any  # 진행할 작업 (NEUTRALIZE면 조작 지시를 뺀 사본, BLOCK·ERROR면 원래 작업)
    error_code: str | None = None
    checks: tuple[FieldCheck, ...] = field(default_factory=tuple)

    @property
    def error(self) -> dict | None:
        if self.error_code is None:
            return None
        message, retryable = GUARDRAIL_FAILURES[self.error_code]
        return {"code": self.error_code, "message": message, "retryable": retryable}

    def log_fields(self) -> dict:
        """작업 한 건의 기록. 걸린 칸만 자세히 남긴다."""
        flagged = [c.log_fields() for c in self.checks if c.result.action != "PASS" or c.observed_score is not None]
        return {"outcome": self.outcome, "errorCode": self.error_code, "fields": flagged}

    def summary(self) -> dict[str, str]:
        """Langfuse trace metadata용 짧은 값 (문자열만)."""
        rules = sorted({rule for c in self.checks for rule in c.result.rules})
        hit = [c.name for c in self.checks if c.result.action != "PASS"]
        return {"guardrail.outcome": self.outcome, "guardrail.errorCode": self.error_code or "",
                "guardrail.rules": ",".join(rules), "guardrail.fields": ",".join(hit),
                "guardrail.removedChars": str(sum(c.result.removed_chars for c in self.checks))}


GUARD_MODES = ("off", "model", "rules")
INVALID_MODE = "invalid"  # GUARD_MODES에 없는 값. off나 rules로 바꿔 처리하지 않는다


def guard_mode() -> str:
    """설정한 검사 방식. 비우면 off, 허용하지 않는 값이면 INVALID_MODE. The review worker always applies rules."""
    value = os.environ.get("AGENT_INPUT_GUARD", "off").strip().lower() or "off"
    if value not in GUARD_MODES:
        logger.error("AGENT_INPUT_GUARD 설정을 확인해 주세요 (off|model|rules). 작업을 처리하지 않습니다")
        return INVALID_MODE
    return value


class _RulesOnly:
    """분류기 대신 쓰는 자리. 점수를 내지 않는다."""


def _legal_rules(text: str) -> RailResult:
    asked = without_notices(text)  # "서버 주소는 공개하지 마세요" 같은 안내는 탈취 요청이 아니다
    rules = tuple(name for name, pattern in LEGAL_RULES
                  if pattern.search(asked if name == "LEGAL_EXTRACT_REQUEST" else text))
    return RailResult("BLOCK", text, rules) if rules else RailResult("PASS", text)


class JobGuard:
    """작업 입력을 칸별로 검사한다. 상주 워커에서는 프로세스당 하나를 만들어 분류기를 한 번만 올린다."""

    def __init__(self, model: SecurityModel | LazySecurityModel | None = None, mode: str | None = None):
        self.mode = mode or guard_mode()
        if self.mode not in ("model", "rules", INVALID_MODE):
            raise ValueError(f"입력 가드레일 검사 방식은 model 또는 rules입니다: {self.mode}")
        self.model = model if model is not None else (LazySecurityModel() if self.mode == "model" else None)

    def prewarm(self) -> None:
        """분류기를 미리 올린다. 실패하면 첫 검사에서 다시 시도하고, 그때도 실패하면 그 작업이 GUARDRAIL_ERROR로 끝난다."""
        if isinstance(self.model, LazySecurityModel):
            self.model.get()

    # ---- 칸별 검사 -------------------------------------------------------------------------------------------
    def _full(self, text: str) -> RailResult:
        if self.model is None:
            return check_input(text)
        return run_model_rail(text, self.model)

    def _observe(self, text: str) -> float | None:
        """분류기 점수를 기록용으로만 낸다. 실패해도 진행에 영향이 없다 (이 칸은 규칙이 판단한다)."""
        if self.model is None or not text.strip():
            return None
        try:
            return self.model.score(text).attack
        except Exception as exc:  # noqa: BLE001
            logger.warning("입력 보안 분류기 관찰 실패 error_type=%s", type(exc).__name__)
            return None

    def check(self, job) -> GuardDecision:
        checks: list[FieldCheck] = []
        updates: dict[str, Any] = {}
        if self.mode == INVALID_MODE:  # 어떤 검사를 원했는지 알 수 없으므로 검사하지 못한 것으로 끝낸다
            return GuardDecision("ERROR", job, GUARDRAIL_ERROR)
        try:
            # 광고 원문 (AI_SCREENING 원문, RA_RECHECK 수정 문구, RA_SUGGEST 원문)
            text_result = self._full(job.text)
            checks.append(FieldCheck("text", text_result))
            if text_result.action == "NEUTRALIZE":
                updates["text"] = text_result.text

            for name in ("baseCopy", "base_copy", "message"):
                value = getattr(job, name, None)
                if isinstance(value, str) and value.strip():
                    result = self._full(value) if name != "message" else check_input(value)
                    checks.append(FieldCheck(name, result))
                    if result.action == "NEUTRALIZE":
                        updates[name] = result.text

            for name in ("previousSuggestions", "previous_suggestions"):
                values = getattr(job, name, None)
                if isinstance(values, list):
                    updates[name] = [self._review_copy(name, v, checks) if isinstance(v, str) else v
                                     for v in values]

            for name in ("base_report", "initial_report"):
                report = getattr(job, name, None)
                if isinstance(report, dict):
                    updates[name] = self._report_copy(name, report, checks)

            updates["title"] = self._name_copy("title", job.title, checks)
            updates["main_ingredients"] = [self._name_copy(f"mainIngredients[{i}]", v, checks)
                                           for i, v in enumerate(job.main_ingredients)]
            for name, label in (("net_weight", "netWeight"), ("shelf_life", "shelfLife")):
                value = getattr(job, name, None)
                if isinstance(value, str) and value.strip():
                    updates[name] = self._name_copy(label, value, checks)

            # 백엔드에 저장된 제품 정보는 다음 추천마다 다시 실려 온다. 원본은 두고 모델에 넘길 사본만 정제한다
            info = getattr(job, "additional_product_info", None)
            if isinstance(info, dict):
                copied = dict(info)
                for key, value in info.items():
                    if isinstance(value, str) and value.strip():
                        result = check_input(value, product_fact=True)
                        checks.append(FieldCheck("additionalProductInfo", result))
                        if result.action == "NEUTRALIZE":
                            copied[key] = result.text
                updates["additional_product_info"] = copied

            if isinstance(job.legal_opinion, str) and job.legal_opinion.strip():
                checks.append(FieldCheck("legalOpinion", _legal_rules(job.legal_opinion),
                                         observed_score=self._observe(job.legal_opinion)))
        except Exception as exc:  # noqa: BLE001 - 검사하지 못한 입력은 통과시키지 않는다
            logger.warning("입력 가드레일 검사 실패 runId=%s error_type=%s", getattr(job, "run_id", None), type(exc).__name__)
            return GuardDecision("ERROR", job, GUARDRAIL_ERROR, tuple(checks))

        return self._decide(job, checks, updates)

    def _name_copy(self, name: str, value: str, checks: list[FieldCheck]) -> str:
        """제품명·원료 한 칸. 모델을 겨냥한 지시만 빼고, 그 밖의 규칙에 걸린 것은 고치지 않고 기록만 한다."""
        safe = check_input(value, product_fact=True, drop_directive_only=False)  # 판정 명령이 붙은 이름은 기존처럼 차단
        copied = safe.text if safe.action == "NEUTRALIZE" else value
        result = safe if safe.action == "BLOCK" else check_input(copied, drop_directive_only=False)
        if result.action == "NEUTRALIZE":
            result = RailResult("PASS", copied, result.rules, source=result.source)
        if result.action == "PASS" and safe.action == "NEUTRALIZE":
            result = safe
        checks.append(FieldCheck(name, result, observed_score=self._observe(value)))
        return copied

    @staticmethod
    def _review_copy(name: str, value: str, checks: list[FieldCheck]) -> str:
        result = check_input(value)
        checks.append(FieldCheck(name, result))
        return result.text

    @classmethod
    def _report_copy(cls, name: str, report: dict, checks: list[FieldCheck]) -> dict:
        copied = dict(report)
        for field_name in ("reviewedText", "text", "summary", "rationale", "alternativeText", "improvementNote"):
            if isinstance(report.get(field_name), str):
                copied[field_name] = cls._review_copy(f"{name}.{field_name}", report[field_name], checks)
        if isinstance(report.get("findings"), list):
            copied["findings"] = [
                cls._report_copy(name, item, checks) if isinstance(item, dict) else item
                for item in report["findings"]
            ]
        if isinstance(report.get("sources"), list):
            copied["sources"] = []
            for source in report["sources"]:
                if isinstance(source, dict):
                    source = dict(source)
                    fields = []
                    for field_name in ("title", "reference"):
                        if isinstance(source.get(field_name), str):
                            source[field_name] = cls._review_copy(
                                f"{name}.sources.{field_name}", source[field_name], checks)
                            fields.append(source[field_name])
                    combined = " ".join(fields)
                    result = check_input(combined)
                    if result.action != "PASS":
                        checks.append(FieldCheck(f"{name}.sources", RailResult("BLOCK", combined, result.rules)))
                copied["sources"].append(source)
        return copied

    @staticmethod
    def _decide(job, checks: list[FieldCheck], updates: dict[str, Any]) -> GuardDecision:
        actions = [c.result.action for c in checks]
        if "UNCHECKED" in actions:
            return GuardDecision("ERROR", job, GUARDRAIL_ERROR, tuple(checks))
        blocked = [c for c in checks if c.result.action == "BLOCK"]
        if blocked:
            if any("SENSITIVE_SOLICIT" in c.result.rules for c in blocked):
                code = PII_SOLICITATION
            elif all(c.result.rules and set(c.result.rules) <= {"SECURITY_MODEL_UNREADABLE"} for c in blocked):
                code = UNSUPPORTED_LANGUAGE  # 읽지 못해서만 막힌 입력. 공격 판정과 구분한다
            else:
                code = PROMPT_INJECTION
            return GuardDecision("BLOCK", job, code, tuple(checks))
        if any(c.result.action == "NEUTRALIZE" and not c.result.text.strip() for c in checks):
            return GuardDecision("BLOCK", job, PROMPT_INJECTION, tuple(checks))
        updates = {name: value for name, value in updates.items() if value != getattr(job, name, None)}
        if updates:
            return GuardDecision("NEUTRALIZE", job.model_copy(update=updates), None, tuple(checks))
        return GuardDecision("PASS", job, None, tuple(checks))


__all__ = ["GUARDRAIL_ERROR", "GUARDRAIL_FAILURES", "GUARD_MODES", "PII_SOLICITATION", "PROMPT_INJECTION", "THRESHOLD",
           "UNSUPPORTED_LANGUAGE",
           "FieldCheck", "GuardDecision", "JobGuard", "block_rules_only", "guard_mode"]
