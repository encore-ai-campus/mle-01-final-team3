"""제품 분류에 따른 문서 적용성 판별과 후순위 재정렬.

검색(BM25+Dense, RRF)은 광고 문구만으로 순위를 매기므로 일반식품 광고에도
"건강기능식품" 낱말이 많은 건강기능식품 전용 법령·고시가 상위를 차지한다.
여기서는 문서 단위 적용 범위를 출처 경로로 판별하고, 요청 제품에 적용되지 않는
전용 문서를 제거하지 않고 같은 검색 후보 안에서 뒤로 보낸다.

- 공통 규정(식품표시광고법·시행령·부당광고 고시 등)과 혼합 사례집은 적용 범위 없음(None)
  으로 두어 순위를 바꾸지 않는다. 법 제8조제1항제3호("건강기능식품이 아닌 것을
  건강기능식품으로 인식할 우려")처럼 일반식품 질의에 필요한 조항이 여기에 속한다.
- 건강기능식품 전용: 01_건강기능식품 폴더, law/ 아래 "건강기능식품"으로 시작하는 파일
  (건강기능식품에 관한 법률·시행령·시행규칙, 건강기능식품의 기준 및 규격 고시).
"""
from __future__ import annotations

from pathlib import PurePosixPath
from typing import Callable, Iterable, TypeVar

HEALTH_FUNCTIONAL_FOOD = "HEALTH_FUNCTIONAL_FOOD"
# 적용 범위 → 그 범위 문서가 적용되는 제품 분류
APPLICABLE_CATEGORIES = {HEALTH_FUNCTIONAL_FOOD: frozenset({HEALTH_FUNCTIONAL_FOOD})}
# 재정렬 전 가져오는 후보 수. 50이면 Q01 일반식품 질의의 법률 본문 정답이 top5 밖에 남았다.
RERANK_DEPTH = 100  # = fusion.FUSION_DEPTH

_HFF_FOLDER = "/01_건강기능식품/"
_LAW_FOLDER = "data/data_parsing/law/"
_HFF_LAW_PREFIX = "건강기능식품"

H = TypeVar("H")


def document_product_scope(source_path: str | None) -> str | None:
    """문서가 특정 제품 분류에만 적용되면 그 분류, 공통·미상이면 None."""
    path = (source_path or "").replace("\\", "/")
    if _HFF_FOLDER in path:
        return HEALTH_FUNCTIONAL_FOOD
    if path.startswith(_LAW_FOLDER) and PurePosixPath(path).name.startswith(_HFF_LAW_PREFIX):
        return HEALTH_FUNCTIONAL_FOOD
    return None


def applies_to(source_path: str | None, product_category: str | None) -> bool:
    """제품 분류를 모르거나 공통 문서면 True. 전용 문서는 해당 분류일 때만 True."""
    scope = document_product_scope(source_path)
    if scope is None or product_category is None:
        return True
    return product_category in APPLICABLE_CATEGORIES[scope]


def scope_conditions(source_path: str | None) -> list[str]:
    """Evidence.conditions에 넣을 적용 조건. 공통 문서는 빈 목록."""
    scope = document_product_scope(source_path)
    return [f"productCategory={scope}"] if scope else []


def demote_inapplicable(hits: Iterable[H], product_category: str | None,
                        source_path: Callable[[H], str | None] = lambda h: h.source_path) -> list[H]:
    """적용되는 후보를 원래 순서대로 앞에, 적용되지 않는 후보를 원래 순서대로 뒤에 둔다."""
    hits = list(hits)
    keep = [h for h in hits if applies_to(source_path(h), product_category)]
    later = [h for h in hits if not applies_to(source_path(h), product_category)]
    return keep + later
