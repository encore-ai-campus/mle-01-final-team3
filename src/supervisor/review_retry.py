"""판정 전 재검색 루프 규칙 (반복 추론 루프, 옵션 · 기본 꺼짐).

목적: 판정 모델에 넘기기 전에 검색 결과를 보고 "더 따라갈 근거가 있는지, 근거가 충분한지"를 규칙으로 판단해
다시 탐색한다. 더 찾을 것이 없거나 상한에 닿으면 멈춘다. 판정 모델은 심의 한 건에 1회 그대로다.

한 회차(round)마다 쓰는 방법 (retry-v2)
① 3홉 인용 조항 확장(hop, 비OpenAI): 지금 결과에 있는 법령 조항 중 아직 출발점으로 쓰지 않은 조항(hop_frontier)에서
   그래프 REFERENCES를 따라가 인용 조항을 붙인다. 새로 붙은 조항은 다음 회차의 출발점이 된다.
   새 조항이 하나도 없으면 출발점이 비어 홉은 자연히 멈춘다.
② LLM 보조 전략(guarded_v17_llm, OpenAI 1회): 법령 근거가 부족(evidence_gaps)하고 홉으로 따라갈 출발점도 없을 때만.
   운영자가 OpenAI를 막았거나(llmAllowed=False), 이미 LLM 전략으로 찾았거나, 검색 OpenAI 상한을 썼으면 건너뛴다.

retry-v1과 달라진 점: v1은 "법령 근거 0건"일 때만 루프를 시작했다. 그런데 3홉은 찾은 법령 조항에서 출발하므로
0건이면 붙일 것이 없고, 운영 전략(guarded_v17_llm)은 이미 LLM을 써서 ②도 쓸 수 없었다. 그래서 운영 기준으로는
루프가 거의 돌지 않았다. v2는 홉을 "근거가 있을 때 더 따라가는" 방법으로, LLM을 "근거가 없을 때 다시 찾는" 방법으로 나눴다.

제약 (팀 합의 2026-12-15 유지)
- 판정 모델은 심의 한 건에 1회. 이 루프는 검색 단계에서만 반복한다(판정 전).
- OpenAI는 검색에서 최대 1회(SEARCH_OPENAI_LIMIT).
- 루프는 RetryPolicy.limit회까지만 돈다(처음 검색은 빼고 센다). 2회차 홉은 1회차에 붙은 인용 조항에서 다시 출발한다.

RetryPolicy·gap 목록·쓴 방법 목록·회차 기록은 모두 체크포인터에 저장할 수 있는 값(dict·문자열·숫자)이다.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from .review_plan import LLM_STRATEGY, SEARCH_OPENAI_LIMIT, legal_result_count

logger = logging.getLogger(__name__)

RETRY_RULES_VERSION = "retry-v2"
DEFAULT_RETRY_LIMIT = 2   # 다시 찾는 횟수의 상한 (처음 검색은 빼고 센다). 시작값이며 측정해 조정한다
DEFAULT_MIN_LEGAL = 1     # 법령 근거가 이보다 적으면 부족으로 본다 (1 = 0건일 때만, 안전장치와 같은 발동 지점)


@dataclass(frozen=True)
class RetryPolicy:
    """재검색 루프 설정. 충분성 규칙(min_legal)과 반복 상한(limit)만 담는다."""
    limit: int = DEFAULT_RETRY_LIMIT
    min_legal: int = DEFAULT_MIN_LEGAL
    version: str = RETRY_RULES_VERSION


def evidence_gaps(payload: dict, policy: RetryPolicy) -> list[str]:
    """근거가 부족한 이유 목록. 비어 있으면 충분하다는 뜻이다.

    검색 자체가 실패(FAILED)한 경우는 다시 찾아 메울 수 없으므로 빈 목록을 돌려준다
    (to_evidence가 실패를 그대로 처리한다).
    """
    if not payload or payload.get("status") == "FAILED":
        return []
    gaps: list[str] = []
    legal = legal_result_count(payload)
    if legal < policy.min_legal:
        gaps.append(f"법령 근거 {legal}건 (최소 {policy.min_legal}건 필요)")
    return gaps


HOP_METHOD = "hop"  # 3홉 인용 조항 확장 (비OpenAI). review_retry가 쓴 방법 목록에 이 토큰으로 남긴다


def next_strategy(plan: dict | None, methods_tried: list[str], openai_used: int) -> str | None:
    """다음에 쓸 더 센 검색 전략(LLM). 없으면 None.

    LLM 전략을 이미 썼거나, 운영자가 OpenAI를 막았거나(llmAllowed=False), 검색 OpenAI 상한이 남지 않으면 None이다.
    """
    if not plan:
        return None
    if (plan.get("strategy") != LLM_STRATEGY and plan.get("llmAllowed", False)
            and LLM_STRATEGY not in methods_tried
            and openai_used + 1 <= SEARCH_OPENAI_LIMIT):
        return LLM_STRATEGY
    return None


def legal_chunk_ids(payload: dict) -> list[str]:
    """응답의 법령 근거 chunkId (응답 순서, 중복 제거)."""
    return list(dict.fromkeys(r["chunkId"] for r in (payload or {}).get("results") or []
                              if r.get("evidenceType") == "LEGAL_PROVISION" and r.get("chunkId")))


def hop_frontier(payload: dict, expanded: list[str]) -> list[str]:
    """다음 홉 회차의 출발 조항: 지금 법령 근거 중 아직 출발점으로 쓰지 않은 것. 비면 홉을 멈춘다."""
    if not payload or payload.get("status") == "FAILED":
        return []
    done = set(expanded)
    return [cid for cid in legal_chunk_ids(payload) if cid not in done]


def next_method(plan: dict | None, methods_tried: list[str], openai_used: int, *, payload: dict,
                policy: RetryPolicy, hop_available: bool, expanded: list[str] = ()) -> str | None:
    """이번 회차에 쓸 방법. 없으면 None (루프를 멈춘다).

    ① 홉을 쓸 수 있고 출발 조항(hop_frontier)이 남아 있으면 HOP_METHOD("hop").
    ② 법령 근거가 부족하면 LLM 보조 전략(조건은 next_strategy).
    둘 다 아니면 None. 반복 상한(policy.limit)은 그래프가 센다.
    """
    if hop_available and hop_frontier(payload, list(expanded)):
        return HOP_METHOD
    if evidence_gaps(payload, policy):
        return next_strategy(plan, methods_tried, openai_used)
    return None


def make_hop_augmenter(hop_items):
    """service.hop_items(request, origins, exclude=...)를 재검색 루프가 쓰는 보강 함수로 감싼다.

    반환 함수는 (job, request, payload, origins) → 병합 payload.
    origins(이번 회차 출발 조항)에서 3홉 인용 조항을 찾아 payload 뒤에 붙인다. 이미 payload에 있는 조항은 제외한다.
    request는 처음 §11 검색 요청이어야 한다(회차마다 같은 요청으로 보완 요청을 만든다).
    출발 조항이 없거나, 검색이 실패했거나, 그래프 장애·병합 오류면 원본 그대로 돌려준다.
    """
    def augment(job, request: dict, payload: dict, origins: list[str]) -> dict:
        # 순환 import 방지: 검색 스냅샷 병합 도구는 호출 시점에 불러온다
        from src.retrieval.search_snapshot import merge_supplementary, response_json, supplementary_request
        if payload.get("status") == "FAILED" or not origins:
            return payload
        present = [r.get("chunkId") for r in payload.get("results") or [] if r.get("chunkId")]
        try:
            req = supplementary_request(request, payload, ["LEGAL_PROVISION"])
            extra = response_json(hop_items(req, list(origins), exclude=present))
            if extra.get("status") == "FAILED":
                return payload
            return merge_supplementary(payload, extra)
        except Exception as exc:  # noqa: BLE001 - 홉 확장 실패는 지금까지의 근거로 계속 판정한다
            logger.warning("3홉 확장 실패 runId=%s 지금까지의 결과로 계속합니다: %s: %s",
                           getattr(job, "run_id", "?"), type(exc).__name__, exc)
            return payload
    return augment


def retry_limit_from_env(env=None) -> int:
    """AGENT_REVIEW_RETRY_LIMIT(없거나 잘못되면 기본값). 1보다 작으면 1로 올린다."""
    env = os.environ if env is None else env
    raw = (env.get("AGENT_REVIEW_RETRY_LIMIT") or "").strip()
    if not raw:
        return DEFAULT_RETRY_LIMIT
    try:
        value = int(raw)
    except ValueError:
        logger.warning("AGENT_REVIEW_RETRY_LIMIT가 숫자가 아니라 기본값 %d을 씁니다: %r", DEFAULT_RETRY_LIMIT, raw)
        return DEFAULT_RETRY_LIMIT
    return max(1, value)


def policy_from_env(env=None) -> RetryPolicy:
    """환경 변수로 RetryPolicy를 만든다. min_legal은 코드 기본값을 쓴다(규칙 변경은 사람이 검토)."""
    return RetryPolicy(limit=retry_limit_from_env(env))
