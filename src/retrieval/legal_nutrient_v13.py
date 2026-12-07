"""guarded_v13: guarded_v12 + 영양성분 기능 표시 광고의 가설 질의 조정 두 가지.

배경(docs/experiments/search_first_stage_diagnosis_2026-12-06.md §12·§13): v12 최초 검색으로 판정하면
영양성분 함량·기능 광고(M0248 판토텐산, M0250 비타민 B12)에 별표 1 제4호 다목(R020, 사실과 다른 내용)이
붙고, 모델이 그 조항으로 적합 광고를 부적합 판정했다. 이 광고의 판단 근거는 별표 1 제3호 가목(R013,
공전에서 정한 영양성분의 기능·함량 표시는 예외)과 공전 요건이다.

규칙 (광고 문구가 공전 영양성분 이름 + 기능 표현에 맞을 때만, v12 `nutrient_claim_target` 기준)
  - 함량 수치 가설(v10 factual_content: 4호 가목·다목 질의)을 끈다. 숫자는 공전 일일섭취량 표기다.
  - 영양성분 예외 가설(v8 nutrition_function_exception)을 켠다. v8 규칙은 '칼슘·비타민·철·아연·영양성분'
    다음에 '형성·보호·필요·도움'이 올 때만 켜져서 판토텐산 같은 다른 공전 영양성분을 놓쳤다.
법 조문(시행령 별표 1 제3호 가목)에서 만든 규칙이다. 정답·청크 ID는 쓰지 않는다.
"""
from __future__ import annotations

from src.retrieval.legal_query_expansion import LegalQuery
from src.retrieval.legal_recall_v8 import _PRIORITY_RULES, _RULES as V8_RULES

STRATEGY_VERSION = "ad-copy-legal-v13-nutrient-claim"
EXCEPTION_RULE = "nutrition_function_exception"
DROPPED_RULES = frozenset({"factual_content"})
_EXCEPTION_QUERY = next(query for name, _, query in V8_RULES if name == EXCEPTION_RULE)


def nutrient_queries_v13(queries: list[LegalQuery], nutrient_claim: bool, limit: int = 3) -> list[LegalQuery]:
    """영양성분 기능 표시 광고면 함량 수치 가설을 빼고 영양성분 예외 가설을 넣는다. 아니면 그대로 둔다.

    예외 가설은 질병 예방·치료 가설 바로 다음에 둔다(상한 안에 남도록).
    """
    if not nutrient_claim:
        return queries
    kept = [q for q in queries if q.rule not in DROPPED_RULES]
    if EXCEPTION_RULE not in {q.rule for q in kept}:
        at = sum(q.rule in _PRIORITY_RULES for q in kept)
        kept.insert(at, LegalQuery(EXCEPTION_RULE, _EXCEPTION_QUERY))
    return kept[:limit]
