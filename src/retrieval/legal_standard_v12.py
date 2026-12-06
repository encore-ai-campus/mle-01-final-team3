"""guarded_v12: guarded_v11 위에 건강기능식품 공전(기준 및 규격) 선택 규칙 두 개를 더한다.

배경(docs/experiments/search_first_stage_diagnosis_2026-12-06.md §6-4, §11):

1. 일반식품 영양성분 기능 표시 (법 조문 기반)
   시행령 별표 1 제3호 가목(R013)은 「건강기능식품에 관한 법률」 제14조에 따른 건강기능식품의 기준 및
   규격에서 정한 **영양성분의 기능 및 함량**을 나타내는 표시·광고를 건강기능식품 오인 광고에서 뺀다.
   그래서 일반식품 광고라도 "비타민 B12는 정상적인 엽산 대사에 필요"처럼 영양성분 기능을 말하면,
   적합 여부를 가리려면 공전의 그 영양성분 '3) 제품의 요건'(기능성 내용·일일섭취량)을 봐야 한다.
   v8 이후 정렬은 공전을 건강기능식품 전용 문서로 보고 일반식품에서 뒤로 보내므로 이 근거가 빠졌다.
   → 건강기능식품이 아닌 광고가 공전 영양성분(1-1 ~ 1-28) 이름과 기능 표현을 함께 쓰면, 그 영양성분의
     '제품의 요건' 청크 1개를 덧붙인다(최대 +1). 이름은 공전 항목 제목에서 읽고, 고르는 기준은 유사도가
     아니라 이름 일치다.

2. 건강기능식품 광고도 이름이 맞는 영양성분 요건을 먼저 (train G20·G15)
   건강기능식품 광고는 제품 전용 문서를 검색 순위대로 앞당기는데(v9), 영양성분 광고에서 다른 영양성분이나
   기능성 원료 청크가 먼저 와서 광고한 영양성분의 '제품의 요건'이 잘렸다.
   → 같은 이름 일치 규칙으로 찾은 요건 청크가 후보에 있으면 제품 전용 문서 중 맨 앞에 둔다(결과 수 그대로).

3. 시험법 문서는 기준·규격 뒤로
   같은 고시의 「제4. 건강기능식품 시험법」은 실험 방법 문서라서 광고 내용 판단 근거가 아니다. 그런데 검색
   순위가 앞서면 제품 전용 문서 자리를 가져가 기준·규격(제1~제3) 청크를 밀어냈다(train G20).
   → 제품 전용 문서 안에서 시험법 문서를 기준·규격 문서 뒤에 둔다(제거하지 않음).

정답·청크 ID 목록을 규칙에 쓰지 않는다.
"""
from __future__ import annotations

import re
from typing import Iterable, TypeVar

from src.retrieval.legal_selection_v9 import item_headings
from src.retrieval.product_applicability import (
    HEALTH_FUNCTIONAL_FOOD, applies_to, document_product_scope, is_judgment_provision,
)

STRATEGY_VERSION = "ad-copy-legal-v12-standard-nutrient-exception"
H = TypeVar("H")

_NUTRIENT_HEADING = re.compile(r"^1-\d+\s*(.+)$", re.S)  # 공전 제3. 1. 영양성분 항목 제목
_REQUIREMENT = "3) 제품의 요건"
_ALIAS = re.compile(r"^(.+?)\(또는(.+?)\)$")  # '셀레늄(또는셀렌)'
_FUNCTION = re.compile(r"필요|도움|형성|유지|보호|생성|대사|흡수|이용|작용|기능")
_TEST_METHOD_FILE = re.compile(r"기준\s*및\s*규격_\(제4\)")
_SPACE = re.compile(r"\s+")
_HANGUL = re.compile(r"[가-힣]")


def nutrient_requirements(chunks: Iterable[dict]) -> dict[str, str]:
    """공전 영양성분 이름(공백 제거) → 그 항목의 '3) 제품의 요건' 청크 ID."""
    chunks = list(chunks)
    text = {chunk["chunk_id"]: (chunk.get("text") or "").strip() for chunk in chunks}
    table: dict[str, str] = {}
    for body, heading in item_headings(chunks).items():
        match = _NUTRIENT_HEADING.match(text.get(heading, ""))
        if not match or not text[body].startswith(_REQUIREMENT):
            continue
        name = _SPACE.sub("", match.group(1))
        alias = _ALIAS.match(name)
        for key in (alias.groups() if alias else (name,)):
            table.setdefault(key, body)
    return table


def match_nutrient(text: str, table: dict[str, str]) -> str | None:
    """광고 문구에 처음 나오는 공전 영양성분의 요건 청크 ID. 같은 자리면 긴 이름.

    '비타민B1'은 뒤에 숫자가 오면('비타민B12') 맞지 않는다. 한 글자 이름('철')은 뒤에 한글이 오면
    '분'('철분')일 때만 맞는다('철저히' 제외).
    """
    compact = _SPACE.sub("", text or "")
    best = None
    for name, chunk_id in table.items():
        for found in re.finditer(re.escape(name), compact):
            after = compact[found.end():found.end() + 1]
            if after.isdigit() or (len(name) == 1 and _HANGUL.match(after or " ") and after != "분"):
                continue
            key = (found.start(), -len(name))
            if best is None or key < best[0]:
                best = (key, chunk_id)
            break
    return best[1] if best else None


def nutrient_claim_target(text: str, table: dict[str, str]) -> str | None:
    """영양성분 이름과 기능 표현을 함께 쓴 광고이면 그 영양성분의 공전 요건 청크 ID."""
    return match_nutrient(text, table) if _FUNCTION.search(text or "") else None


def nutrient_exception_target(text: str, product_category: str | None, table: dict[str, str]) -> str | None:
    """건강기능식품이 아닌 광고의 영양성분 기능 표시이면 덧붙일 공전 요건 청크 ID."""
    if product_category in (None, HEALTH_FUNCTIONAL_FOOD):
        return None
    return nutrient_claim_target(text, table)


def is_test_method(source_path: str | None) -> bool:
    return bool(_TEST_METHOD_FILE.search((source_path or "").replace("\\", "/").rsplit("/", 1)[-1]))


def prioritize_scoped_v12(hits: Iterable[H], product_category: str | None, preferred: str | None = None) -> list[H]:
    """v9 prioritize_scoped와 같되, 적용되는 제품 전용 문서 안에서 preferred(이름이 맞는 영양성분 요건)를
    맨 앞에, 시험법 문서를 뒤에 둔다."""
    def key(hit):
        if not applies_to(hit.source_path, product_category):
            return (3, (), 0)
        if is_judgment_provision(hit.source_path, hit.chunk_id):
            return (0, (), 0)
        if product_category is not None and document_product_scope(hit.source_path) is not None:
            return (1, (hit.chunk_id != preferred, is_test_method(hit.source_path)), hit.rank)
        return (2, (), 0)
    return sorted(hits, key=key)
