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

적용되는 후보 안에서는 부당 표시·광고 판정 조항을 앞에 둔다(같은 묶음 안 순서는 유지).
광고 문구만으로 검색하면 "어떤 조항 위반인가"에 답하는 판정 조항보다 표시기준·유형 청크가
앞서기 때문이다. 판정 조항:
  - 식품 등의 표시ㆍ광고에 관한 법률 제8조(부당한 표시 또는 광고행위의 금지). 제8조의2 제외.
  - 같은 법 시행령 제3조(부당한 표시 또는 광고의 내용)와 별표 1.
  - 식품등의 부당한 표시 또는 광고의 내용 기준 고시 제2조의 세부 본문 청크.
    현재 단일 5,126자 제2조 청크는 판정 조항 우선순위에서 제외한다.
"""
from __future__ import annotations

import re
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
_HANGUL_ONLY = re.compile(r"[^가-힣]")
_JUDGMENT_SEARCH_ROW = re.compile(
    # 법 제8조제1항 각 호: 7d237411(법률 제20826호, ~2026-11-26), 91ecaf0c(법률 제21707호, 2026-11-27~)
    r"^(?:426e03491e10c123:B001:R\d+|(?:7d237411cc7cb62e|91ecaf0c8f7a4dda):A008:P001:I\d+)$")
# (파일명 한글만 남긴 값, 판정 조항 청크 ID 패턴)
_JUDGMENT_PROVISIONS = (
    ("식품등의표시광고에관한법률본문", re.compile(r":A008(?::(?:P|I|M)\d+)*$")),
    # 2026-12-18 추가한 새 판 파일: "식품 등의 표시ㆍ광고에 관한 법률(법률)(제21707호)(20261127).json"
    ("식품등의표시광고에관한법률법률제", re.compile(r":A008(?::(?:P|I|M)\d+)*$")),
    ("식품등의표시광고에관한법률시행령", re.compile(r":(?:A003|B001)(?::|$)")),
    ("식품등의부당한표시또는광고의내용기준", re.compile(r":A002:(?:P|I|M)\d+(?::(?:P|I|M)\d+)*$")),
)

H = TypeVar("H")


def is_judgment_search_candidate(chunk_id: str) -> bool:
    """전용 검색 대상: 시행령 별표 1 행과 법 제8조제1항 각 호."""
    return bool(_JUDGMENT_SEARCH_ROW.fullmatch(chunk_id))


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


def is_judgment_provision(source_path: str | None, chunk_id: str | None) -> bool:
    """부당 표시·광고 판정 조항 청크인지(모듈 설명의 목록)."""
    stem = _HANGUL_ONLY.sub("", PurePosixPath((source_path or "").replace("\\", "/")).stem)
    for name, pattern in _JUDGMENT_PROVISIONS:
        if name in stem:
            return bool(pattern.search(chunk_id or ""))
    return False


def demote_inapplicable(hits: Iterable[H], product_category: str | None,
                        source_path: Callable[[H], str | None] = lambda h: h.source_path) -> list[H]:
    """적용되는 후보를 원래 순서대로 앞에, 적용되지 않는 후보를 원래 순서대로 뒤에 둔다."""
    hits = list(hits)
    keep = [h for h in hits if applies_to(source_path(h), product_category)]
    later = [h for h in hits if not applies_to(source_path(h), product_category)]
    return keep + later


def prioritize(hits: Iterable[H], product_category: str | None) -> list[H]:
    """적용 판정 조항 → 적용 나머지 → 적용 불가 전용 문서. 각 묶음 안은 원래 순서."""
    def tier(hit):
        if not applies_to(hit.source_path, product_category):
            return 2
        return 0 if is_judgment_provision(hit.source_path, hit.chunk_id) else 1
    return sorted(hits, key=tier)  # sorted는 안정 정렬
