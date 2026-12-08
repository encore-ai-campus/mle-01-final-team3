"""Post-retrieval clause eligibility. Does not alter chunks, vectors or queries.

The sidecar clause condition is deliberately narrow and versioned: the food
advertising decree is a common document, but its annex item 3 applies only
when the product is not health functional food. Unknown product category must
not be treated as proof of inapplicability.
"""
from __future__ import annotations

import re

GUARD_VERSION = "legal-candidate-guard-v1"
ANNEX1_R012 = "426e03491e10c123:B001:R012"
_FUNCTION_TOPIC = re.compile(
    r"혈행|체지방|키성장|장건강|갱년기|면역|피로|항산화|기억력|관절|눈건강|간건강")
_FUNCTION_PREDICATE = re.compile(r"도움|개선|감소|성장|강화|회복|증진|보호|건강")


def clause_applicable(hit, product_category: str | None) -> bool:
    """Exclude only a clause with a known, verified product-class conflict."""
    return not (hit.chunk_id == ANNEX1_R012 and product_category == "HEALTH_FUNCTIONAL_FOOD")


# 법 제8조제1항제3호(건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려)의 코드.
# 근거 행이 R012(별표 1 제3호)든 법 본문 제3호 청크든 코드로 판별해, 청크 ID가 바뀌어도 걸러진다.
NON_HFF_ONLY_CODES = frozenset({"3"})


def codes_conflict_with_product(codes, product_category: str | None) -> bool:
    """건강기능식품 접수 건에서 코드가 모두 제3호뿐인 근거면 True (적용될 수 없는 조항)."""
    return (product_category == "HEALTH_FUNCTIONAL_FOOD" and bool(codes)
            and set(codes) <= NON_HFF_ONLY_CODES)


def functional_claim_signal(ad_text: str, product_category: str | None) -> bool:
    """A retrieval hypothesis, never a violation decision or proof."""
    if product_category not in {"GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"}:
        return False
    compact = re.sub(r"\s+", "", ad_text)
    return ("건강기능식품" in compact or "기능성" in compact
            or bool(_FUNCTION_TOPIC.search(compact) and _FUNCTION_PREDICATE.search(compact)))


def r012_eligible(hit, ad_text: str, product_category: str | None) -> bool:
    if hit.chunk_id != ANNEX1_R012:
        return True
    if product_category is None:
        return True
    return clause_applicable(hit, product_category) and functional_claim_signal(ad_text, product_category)


def reservation_rejection(hit, ad_text: str, product_category: str | None, *,
                          original_ids: set[str], subset_original_top3: set[str],
                          derived_top3: set[str], example_ids: set[str]) -> str | None:
    """Return a post-retrieval rejection reason, or None for an eligible row.

    A new code alone is not enough: the row also needs support from the full
    original search, a high rank in the restricted original/derived search,
    or the already-thresholded example matcher.
    """
    if not clause_applicable(hit, product_category):
        return "product_condition"
    if hit.chunk_id == ANNEX1_R012 and not functional_claim_signal(ad_text, product_category):
        return "no_functional_claim"
    if hit.chunk_id not in (original_ids | subset_original_top3 | derived_top3 | example_ids):
        return "weak_retrieval"
    return None
