"""guarded_v9: guarded_v8 위에 법령 결과 선택 단계만 바꾼다 (질의·후보 풀·판정 행 예약은 v8과 같음).

배경(docs/experiments/search_first_stage_diagnosis_2026-12-06.md): 건강기능식품 광고에서 필요한
「건강기능식품의 기준 및 규격」(공전) 청크가 후보 풀 1~6위에 있어도 최종 결과에 남지 않았다.
  1. 조문 번호가 있는 청크를 쪽 번호만 있는 청크 앞에 두는 정렬 때문에, 공전이 유기식품법 시행규칙 같은
     무관한 법령 조문 뒤로 밀렸다.
  2. 판정 행 3칸 예약 뒤 남은 2칸 중 마지막 칸을 영양성분 예외 행(별표 1 3호 가목)이 가져갔다.
  3. 공전 정답은 원료 항목 제목 청크('1-12 비타민 B12')와 그 항목의 '3) 제품의 요건' 청크가 함께인데,
     짧은 제목 청크는 질의 순위가 낮다.

v9 변경:
  - prioritize_scoped: 판정 조항 → 요청 제품 전용 문서(검색 순위대로) → 공통 나머지 → 적용 불가 전용 문서.
    제품 전용 문서는 제품 분류가 그 문서 범위와 같을 때만 앞당긴다(현재 건강기능식품만 해당).
  - preserve_exception_keep_top: 예외 행은 v8과 같이 코드를 잃지 않는 범위에서 넣되, 제품 전용 문서 중
    가장 앞선 1개는 밀어내지 않는다.
  - attach_item_heading: 선택 결과에 기준규격 문서의 항목 본문 청크가 있으면 가장 앞선 것 하나에 대해
    같은 항목 제목 청크를 덧붙인다(최대 +1). 질의 유사도가 아니라 문서 구조(같은 문서, 앞선 제목)로 찾는다.
정답·청크 ID 목록을 규칙에 쓰지 않는다.
"""
from __future__ import annotations

import re
from typing import Callable, Iterable, TypeVar

from src.retrieval.product_applicability import applies_to, document_product_scope, is_judgment_provision

STRATEGY_VERSION = "ad-copy-legal-v9-scoped-standard-selection"
H = TypeVar("H")

# 기준규격(공전) 문서: 출처 경로에 이 폴더가 있고 청크 ID가 ...:PGnnn:Snnnn 형식
_STANDARD_FOLDER = "/기준규격/"
_SECTION_ID = re.compile(r":PG\d+:S(\d+)$")
# 항목 제목: '1-12 비타민 B', '2-3 홍삼' 처럼 '번호-번호 이름'만 있는 짧은 청크
_ITEM_HEADING = re.compile(r"^\d+-\d+\s+\S")
_HEADING_MAX_CHARS = 40


def is_product_scoped(hit) -> bool:
    """판정 조항이 아닌 제품 전용 문서 청크(예: 건강기능식품 공전, 건강기능식품법 시행규칙)."""
    return (document_product_scope(hit.source_path) is not None
            and not is_judgment_provision(hit.source_path, hit.chunk_id))


def prioritize_scoped(hits: Iterable[H], product_category: str | None) -> list[H]:
    """판정 조항 → 적용되는 제품 전용 문서(검색 순위 rank 순) → 공통 나머지 → 적용 불가 전용 문서.

    판정 조항·공통 나머지·적용 불가 묶음 안은 들어온 순서(조문 우선 정렬 결과)를 그대로 둔다.
    제품 분류를 모르면(None) 제품 전용 문서를 앞당기지 않는다.
    """
    def key(hit):
        if not applies_to(hit.source_path, product_category):
            return (3, 0)
        if is_judgment_provision(hit.source_path, hit.chunk_id):
            return (0, 0)
        if product_category is not None and document_product_scope(hit.source_path) is not None:
            return (1, hit.rank)
        return (2, 0)
    return sorted(hits, key=key)


def preserve_exception_keep_top(selected: list, candidates: list, codes: Callable) -> list:
    """v8 preserve_exception과 같되, 앞선 제품 전용 문서 1개는 교체 대상에서 뺀다."""
    protected = next((hit.chunk_id for hit in selected if is_product_scoped(hit)), None)
    present = {hit.chunk_id for hit in selected}
    old_codes = {code for hit in selected for code in codes(hit)}
    for candidate in candidates[:3]:
        if candidate.chunk_id in present or codes(candidate):
            continue
        for index in reversed(range(len(selected))):
            if selected[index].chunk_id == protected:
                continue
            remainder = selected[:index] + selected[index + 1:]
            if old_codes <= {code for hit in remainder for code in codes(hit)}:
                return remainder[:index] + [candidate] + remainder[index:]
    return selected


def item_headings(chunks: Iterable[dict]) -> dict[str, str]:
    """기준규격 문서의 항목 본문 청크 ID → 같은 항목 제목 청크 ID.

    같은 문서 안에서 절 번호(Snnnn) 순서로 훑으며, 가장 최근에 나온 제목 청크를 뒤따르는 청크의 제목으로 본다.
    제목보다 앞선 청크와 제목 청크 자신은 넣지 않는다.
    """
    by_document: dict[str, list[tuple[int, str, str]]] = {}
    for chunk in chunks:
        cid = chunk["chunk_id"]
        match = _SECTION_ID.search(cid)
        if match and _STANDARD_FOLDER in (chunk.get("source_path") or "").replace("\\", "/"):
            by_document.setdefault(chunk.get("document_id") or cid.split(":")[0], []).append(
                (int(match.group(1)), cid, (chunk.get("text") or "").strip()))
    headings = {}
    for items in by_document.values():
        current = None
        for _, cid, text in sorted(items):
            if _ITEM_HEADING.match(text) and len(text) < _HEADING_MAX_CHARS:
                current = cid
            elif current is not None:
                headings[cid] = current
    return headings


def attach_item_heading(selected: list[H], headings: dict[str, str],
                        make_hit: Callable[[str, int], H | None]) -> list[H]:
    """선택 결과 중 앞선 기준규격 본문 청크 하나의 항목 제목을 끝에 덧붙인다.

    제목이 이미 있거나 make_hit이 None(날짜·범위 제외, 원문 검증 실패)을 돌려주면 그대로 둔다.
    """
    present = {hit.chunk_id for hit in selected}
    for hit in selected:
        heading = headings.get(hit.chunk_id)
        if heading is None:
            continue
        if heading in present:
            return selected
        made = make_hit(heading, len(selected) + 1)
        return selected if made is None else [*selected, made]
    return selected
