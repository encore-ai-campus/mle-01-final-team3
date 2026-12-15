"""심의 계획 단계 ("검토 방식 정하기"): 광고 한 건을 어떻게 심의할지 고정 규칙으로 정한다.

팀 합의 (2026-12-15)
- 계획은 규칙만 쓴다. 규칙은 이 파일에 고정하고, 바꿀 때는 사람이 검토해 PLAN_RULES_VERSION을 올린다.
  "어려운 경우(규칙이 못 잡는 문구)를 LLM에게 맡기는 일"은 검색 단계(guarded_v17_llm의 의심 조항 질문)가 이미 한다.
- 고르는 범위는 A → B → C 순서로 넓힌다.
  A. 추가 근거 확인(보완 검색) 여부  ← 지금 단계
  B. 검색 전략: LLM 없는 guarded_v17 / LLM 보조 guarded_v17_llm (평가셋으로 OpenAI 호출 비율을 잰 뒤)
  (C. 자기성찰 여부는 없앴다: 자기성찰을 OpenAI 대신 규칙 점검(review_checks)으로 바꿔 늘 돌린다)
- 판정 모델은 심의 한 건에 1회. OpenAI는 검색에서만 최대 1회 (계획·판정 점검은 0회)
- 계획이 실패하거나 늦으면 기본 계획(지금 운영 방식)으로 진행한다. 계획 때문에 보고서가 안 만들어지면 안 된다.
- 안전장치: 계획과 무관하게 법령 근거가 0건이면, LLM 없는 전략으로 찾았을 때만 LLM 전략으로 한 번 더 찾는다.
  운영자가 OpenAI를 쓰지 않으려고 guarded_v17로 설정했으면(llmAllowed=False) 다시 찾지 않는다.

계획(plan)은 체크포인터에 저장할 수 있는 dict다.
    {"version", "strategy", "supplement", "reflection", "llmAllowed", "fallback", "reasons"}
"""
import logging
import time
from collections.abc import Callable

logger = logging.getLogger(__name__)

PLAN_RULES_VERSION = "plan-v1"
LLM_STRATEGY = "guarded_v17_llm"
RULE_STRATEGY = "guarded_v17"
SWITCHABLE_STRATEGIES = (RULE_STRATEGY, LLM_STRATEGY)  # 같은 색인 준비물을 써서 실행 중에 바꿀 수 있는 전략

# OpenAI 호출 상한 (심의 한 건)
SEARCH_OPENAI_LIMIT = 1      # 의심 조항 질문 (재검색 안전장치 포함)
REFLECTION_OPENAI_LIMIT = 0  # 판정 다시 확인은 규칙 점검이라 OpenAI를 쓰지 않는다
OPENAI_LIMIT = SEARCH_OPENAI_LIMIT + REFLECTION_OPENAI_LIMIT
PLAN_SECONDS = 5.0           # 계획 단계가 이보다 오래 걸리면 기본 계획으로 진행한다

Planner = Callable[..., dict]


def default_plan(configured_strategy: str, supplement_available: bool, *, fallback: bool = False,
                 reason: str = "기본 계획") -> dict:
    """지금 운영 방식 그대로의 계획. 계획 단계가 실패하거나 늦을 때도 이것으로 진행한다."""
    return {
        "version": PLAN_RULES_VERSION,
        "strategy": configured_strategy,
        "supplement": supplement_available,
        "reflection": False,
        "llmAllowed": configured_strategy == LLM_STRATEGY,
        "fallback": fallback,
        "reasons": [reason],
    }


def make_plan(job, configured_strategy: str, supplement_available: bool) -> dict:
    """plan-v1 규칙. job은 ReviewJob(광고 문구·제품 유형 등)이다. B·C 규칙은 아직 없다."""
    plan = default_plan(configured_strategy, supplement_available, reason="")
    reasons = []
    # A. 추가 근거 확인: 보완 검색(R3b)은 비용이 거의 없고(0.01초 안팎) 근거 부족 규칙이 스스로 발동을 판단하므로 켠다
    if supplement_available:
        reasons.append("추가 근거 확인 켬 (근거 부족 규칙에 걸릴 때만 실행)")
    else:
        reasons.append("추가 근거 확인 없음 (보완 검색을 쓸 수 없음)")
    # B. 검색 전략: 설정값 그대로 (평가셋 측정 전)
    reasons.append(f"검색 전략 {configured_strategy} (설정값)")
    plan["reasons"] = reasons
    return plan


def plan_review(job, configured_strategy: str, supplement_available: bool, planner: Planner = make_plan,
                clock: Callable[[], float] = time.monotonic) -> dict:
    """계획을 세운다. 오류가 나거나 PLAN_SECONDS를 넘기면 기본 계획을 돌려준다 (심의는 멈추지 않는다)."""
    started = clock()
    try:
        plan = planner(job, configured_strategy, supplement_available)
    except Exception as exc:  # noqa: BLE001 - 계획 실패는 기본 계획으로 진행
        logger.warning("계획을 세우지 못해 기본 계획으로 진행합니다 runId=%s error=%s: %s",
                       job.run_id, type(exc).__name__, exc)
        return default_plan(configured_strategy, supplement_available, fallback=True, reason="계획 실패: 기본 계획")
    if clock() - started > PLAN_SECONDS:
        logger.warning("계획이 %.0f초를 넘겨 기본 계획으로 진행합니다 runId=%s", PLAN_SECONDS, job.run_id)
        return default_plan(configured_strategy, supplement_available, fallback=True, reason="계획 지연: 기본 계획")
    usable = {configured_strategy} | (set(SWITCHABLE_STRATEGIES) if configured_strategy in SWITCHABLE_STRATEGIES else set())
    if plan.get("strategy") not in usable:
        logger.warning("계획의 검색 전략을 쓸 수 없어 기본 계획으로 진행합니다 runId=%s strategy=%s",
                       job.run_id, plan.get("strategy"))
        return default_plan(configured_strategy, supplement_available, fallback=True, reason="전략 불가: 기본 계획")
    if plan.get("strategy") == LLM_STRATEGY and configured_strategy != LLM_STRATEGY:
        # 운영자가 OpenAI를 쓰지 않게 설정했으면 계획도 LLM 전략을 고를 수 없다
        return default_plan(configured_strategy, supplement_available, fallback=True, reason="OpenAI 불허: 기본 계획")
    return plan


def legal_result_count(payload: dict) -> int:
    """검색 응답의 법령 근거 수."""
    return sum(r.get("evidenceType") == "LEGAL_PROVISION" for r in payload.get("results") or [])


def search_openai_calls(strategy: str) -> int:
    """검색 한 번이 쓸 수 있는 OpenAI 호출 수의 상한 (v17_llm은 규칙이 못 잡을 때만 1회)."""
    return 1 if strategy == LLM_STRATEGY else 0


def needs_rescue(plan: dict | None, payload: dict, openai_used: int) -> bool:
    """안전장치: 법령 근거 0건이고, LLM 없이 찾았고, OpenAI를 써도 되고, 검색 상한이 남았을 때 LLM 전략으로 다시 찾는다."""
    if not plan or payload.get("status") == "FAILED" or legal_result_count(payload):
        return False
    return (plan["strategy"] != LLM_STRATEGY and plan.get("llmAllowed", False)
            and openai_used + 1 <= SEARCH_OPENAI_LIMIT)
