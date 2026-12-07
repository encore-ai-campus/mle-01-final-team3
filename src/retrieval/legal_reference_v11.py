"""guarded_v11: 그래프 REFERENCES로 찾은 인용 조항 중 광고에 맞는 1개를 고른다.

시행령 별표 1 제4호 다목·라목은 "제2조 각 호의 사항"을 가리킨다. 제2조는 표시·광고 대상 사항을 다섯 호로 나눈다.
  제1호 명칭·원재료·성분(영양성분)·내용량·제조방법·등급·품질·사용정보
  제2호 제조연월일·생산연월일·소비기한·품질유지기한·산란일
  제3호 유전자변형식품등의 표시
  제4호 이력추적관리
  제5호 축산물 인증(자체안전관리인증기준 등)
광고 문구 유사도로 고르면 "인증" 광고에 제5호, 수치 광고에 제3호가 붙어 맞지 않았다(train 3건 중 1건).
그래서 조문 내용의 낱말로 고른다. 제5호는 축산물 전용이라 운영 제품 분류(축산물 미지원)에서는 고르지 않는다.
제2조가 아닌 인용은 None을 돌려 검색 순위로 고르게 한다.
"""
from __future__ import annotations

import re

ARTICLE2 = "426e03491e10c123:A002"  # 식품 등의 표시ㆍ광고에 관한 법률 시행령 제2조
_RULES = (
    ("I002", re.compile(r"제조일|제조연월일|생산일|생산연월일|소비기한|유통기한|품질유지기한|산란일|"
                        r"\d+\s*(?:개월|년)\s*(?:까지|동안|이내)")),
    ("I003", re.compile(r"유전자변형|GMO", re.IGNORECASE)),
    ("I004", re.compile(r"이력추적")),
)
_DEFAULT = "I001"


def select_cited_item(text: str, targets: frozenset[str] | set[str]) -> str | None:
    """targets가 시행령 제2조 호들이면 광고 문구에 맞는 호 청크 ID, 아니면 None."""
    if not any(t.startswith(ARTICLE2 + ":") for t in targets):
        return None
    for item, pattern in _RULES:
        if pattern.search(text):
            chosen = f"{ARTICLE2}:{item}"
            return chosen if chosen in targets else None
    chosen = f"{ARTICLE2}:{_DEFAULT}"
    return chosen if chosen in targets else None
