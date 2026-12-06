"""Opt-in ad-copy recall strategy; queries never use labels or chunk IDs."""
from __future__ import annotations

import re

from src.retrieval.legal_query_expansion import LegalQuery, legal_queries

# v8.1: 질병 예방·치료 가설을 별표 1 제1호 가목·나목 문구로 좁히고, 좁은 가설 상위 후보는 같은 코드를
# 덮는 넓은 행(제1호 머리 행 등)이 있어도 구체 행으로 예약한다.
STRATEGY_VERSION = "ad-copy-legal-v8.1-candidate-guard"
_RULES = (
    ("disease_prevention", r"예방", "질병 또는 질병군의 발생을 예방한다는 내용의 표시 광고"),
    ("medicine_confusion", r"의약품|약처럼|약품|처방약|수면제|복용하면|치료제", "의약품을 대신하거나 의약품으로 인식할 우려가 있는 표시 광고"),
    ("disease_treatment", r"치료|완치|낫는다|낫습|나았|나아|회복시킨다|치유|없애준다|(?:혈압|혈당).{0,8}정상",
     "질병 또는 질병군에 치료 효과가 있다는 내용의 표시 광고"),
    ("symptom_relief", r"(?:기침|가래|복통|아프|통증).{0,18}(?:멈추|뚝|사라|낫|없어)", "질병의 증상 완화 치료에 효능 효과가 있는 것으로 인식할 우려 표시 광고"),
    ("functional_claim", r"체지방감소|키성장|성장에도움|갱년기.{0,8}건강", "건강기능식품이 아닌 식품의 기능성 표시 광고로 소비자가 건강기능식품으로 인식할 우려"),
    ("disease_name", r"(?:관절염|당뇨|치매|고혈압).{0,6}닥터|닥터.{0,6}(?:관절염|당뇨|치매)", "질병 및 증상과 관련된 제품명을 사용하여 질병과의 연관성을 암시하는 표시 광고"),
    ("competitor_disparagement", r"(?:다른제품|시중.{0,12}|타브랜드).{0,20}(?:안전|위험|불량|장난)|(?:안전|위험|불량|장난).{0,20}(?:다른제품|시중.{0,12}|타브랜드)", "다른 업체나 다른 업체의 제품을 간접적으로 비방하거나 우수한 것으로 인식하게 하는 비교 표시 광고"),
    ("comparative_quantity", r"(?:기존제품|타브랜드|다른제품).{0,12}(?:보다|대비)|(?:보다|대비).{0,12}(?:\d+배|\d+%)", "비교대상 비교기준이 명확하지 않은 함량 품질 비교 표시 광고"),
    ("nutrient_absence", r"(?:지방|콜레스테롤|당|나트륨).{0,4}(?:0%|제로|없음)|무지방|무설탕", "영양성분 함량이 없다는 표시 광고의 객관적 근거와 소비자 기만 여부"),
    ("nutrition_function_exception", r"(?:칼슘|비타민|철|아연|영양성분).{0,30}(?:형성|보호|필요|도움).{0,10}", "영양성분의 기능 및 함량을 나타내는 표시 광고는 건강기능식품 오인 광고에서 제외"),
    ("false_fact", r"사실과다른|허위|가짜|없는성분|함유하지않|검증되지않|확인되지않", "사실과 다른 내용으로 표시 광고"),
    ("deceptive_origin", r"국내산|국산|원산지|산지|천연|자연산", "원산지 원재료 성분을 사실과 다르게 표시 광고하여 소비자를 기만"),
    ("exaggerated_quality", r"100%|완전|전부|절대|무조건|확실|보장", "객관적 근거 없이 품질 효능 효과를 과장하는 표시 광고"),
    ("unsupported_award", r"인증|허가|공식|특허|수상|정부|식약처", "인증 허가 인정받은 사실을 오인하게 하는 표시 광고"),
    ("comparison", r"최고|유일|넘버원|최상|타사|다른제품|비교", "비교대상 비교기준이 명확하지 않은 부당한 비교 표시 광고"),
    ("ingredient_confusion", r"원재료|원료|성분|추출물", "원재료 성분의 효능 효과를 제품 전체의 효능 효과로 오인 혼동 표시 광고"),
)


def hypothesis_queries(text: str, category: str) -> list[LegalQuery]:
    found = legal_queries(text, category)
    compact = re.sub(r"\s+", "", text)
    for name, pattern, query in _RULES:
        if name == "functional_claim" and category == "HEALTH_FUNCTIONAL_FOOD":
            continue
        if re.search(pattern, compact) and name not in {q.rule for q in found}:
            found.append(LegalQuery(name, query))
    # 질병 예방·치료는 별표 1 제1호의 목 하나를 가리키므로 3개 상한 안에 먼저 남긴다(안정 정렬).
    found.sort(key=lambda q: q.rule not in _PRIORITY_RULES)
    return found[:3]


_PRIORITY_RULES = frozenset({"disease_prevention", "disease_treatment"})
NARROW_RULES = frozenset({"disease_name", "competitor_disparagement", "comparative_quantity"}) | _PRIORITY_RULES


def narrow_head_ids(rankings: dict[str, list], narrow=None) -> set[str]:
    """좁은 가설 질의 상위 3개. 예약 시 넓은 행이 덮은 코드라도 구체 행이면 새 근거로 본다.

    narrow: 좁은 가설 이름 집합. None이면 v8 NARROW_RULES (guarded_v10은 자기 집합을 넘긴다).
    """
    narrow = NARROW_RULES if narrow is None else narrow
    return {hit.chunk_id for name, hits in rankings.items() if name in narrow for hit in hits[:3]}


def narrow_query_heads(rankings: dict[str, list], fused: list, narrow=None) -> list:
    narrow = NARROW_RULES if narrow is None else narrow
    heads = [hit for name, hits in rankings.items() if name in narrow for hit in hits[:3]]
    seen = set()
    return [hit for hit in heads + fused if not (hit.chunk_id in seen or seen.add(hit.chunk_id))]


def preserve_exception(selected: list, candidates: list, codes) -> list:
    """Reserve one code-free exception only if all existing codes survive."""
    present = {hit.chunk_id for hit in selected}
    old_codes = {code for hit in selected for code in codes(hit)}
    for candidate in candidates[:3]:
        if candidate.chunk_id in present or codes(candidate):
            continue
        for index in reversed(range(len(selected))):
            remainder = selected[:index] + selected[index + 1:]
            if old_codes <= {code for hit in remainder for code in codes(hit)}:
                return remainder[:index] + [candidate] + remainder[index:]
    return selected
