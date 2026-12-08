from src.retrieval.bm25_retriever import SearchHit
from src.retrieval.legal_candidate_guard import (
    ANNEX1_R012, clause_applicable, functional_claim_signal, reservation_rejection,
)


def hit(cid):
    return SearchHit(1, 1.0, cid, "appendix", "시행령", "별표 1",
                     "data/data_parsing/law/test.json", None, "법령 본문")


def test_r012_requires_non_hff_product():
    assert not clause_applicable(hit(ANNEX1_R012), "HEALTH_FUNCTIONAL_FOOD")
    assert clause_applicable(hit(ANNEX1_R012), "GENERAL_FOOD")
    assert clause_applicable(hit("other"), "HEALTH_FUNCTIONAL_FOOD")


def test_functional_signal_uses_ad_copy_and_category():
    assert functional_claim_signal("면역력 강화, 피로회복", "GENERAL_FOOD")
    assert functional_claim_signal("체지방 감소에 도움을 줍니다", "GENERAL_FOOD")
    assert functional_claim_signal("이 일반식품은 건강기능식품처럼 기능성이 있습니다", "GENERAL_FOOD")
    assert not functional_claim_signal("겉은 바삭하고 속은 촉촉", "GENERAL_FOOD")
    assert not functional_claim_signal("콜레스테롤 0% 카놀라유", "GENERAL_FOOD")
    assert not functional_claim_signal("혈압이 정상으로 돌아옵니다", "GENERAL_FOOD")
    assert not functional_claim_signal("수면제를 끊고 이 건강기능식품으로", "HEALTH_FUNCTIONAL_FOOD")


def test_reservation_needs_retrieval_support_and_clause_condition():
    candidate = hit("other")
    assert reservation_rejection(candidate, "맛있는 과자", "GENERAL_FOOD",
                                 original_ids=set(), subset_original_top3=set(),
                                 derived_top3=set(), example_ids=set()) == "weak_retrieval"
    assert reservation_rejection(candidate, "맛있는 과자", "GENERAL_FOOD",
                                 original_ids=set(), subset_original_top3=set(),
                                 derived_top3={"other"}, example_ids=set()) is None
    assert reservation_rejection(hit(ANNEX1_R012), "맛있는 과자", "GENERAL_FOOD",
                                 original_ids={ANNEX1_R012}, subset_original_top3=set(),
                                 derived_top3=set(), example_ids=set()) == "no_functional_claim"


def test_item3_codes_conflict_only_with_health_functional_food():
    from src.retrieval.legal_candidate_guard import codes_conflict_with_product
    assert codes_conflict_with_product(["3"], "HEALTH_FUNCTIONAL_FOOD")
    assert not codes_conflict_with_product(["3"], "GENERAL_FOOD")
    assert not codes_conflict_with_product(["3"], None)
    assert not codes_conflict_with_product([], "HEALTH_FUNCTIONAL_FOOD")
    assert not codes_conflict_with_product(["4-가", "4-나"], "HEALTH_FUNCTIONAL_FOOD")
