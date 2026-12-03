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
