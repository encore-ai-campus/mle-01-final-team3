from types import SimpleNamespace

import pytest

from src.retrieval.product_applicability import (
    HEALTH_FUNCTIONAL_FOOD, applies_to, demote_inapplicable, document_product_scope, scope_conditions,
)

HFF_LAW = "data/data_parsing/law/건강기능식품에 관한 법률 시행규칙.json"
HFF_NOTICE = "data/data_parsing/01_건강기능식품/법령_고시/현재/표시기준/건강기능식품의 표시기준.json"
HFF_SPEC = "data/data_parsing/law/건강기능식품의+기준+및+규격+일부개정고시(제2026-43호,+2026.6.11.).json"
COMMON_LAW = "data/data_parsing/law/식품등의표시광고에관한법률_본문.json"
GENERAL = "data/data_parsing/02_일반식품/법령_고시/현재/표시기준/식품등의 표시기준_20260517기준.json"
CASEBOOK = "data/data_parsing/해설서, 사례/20220406_온라인_식품·건강기능식품·의약외품·화장품_분야_부당광고_사례집-웹게시용(표지수정).json"


@pytest.mark.parametrize("path", [HFF_LAW, HFF_NOTICE, HFF_SPEC, HFF_NOTICE.replace("/", "\\")])
def test_health_functional_food_only_documents(path):
    assert document_product_scope(path) == HEALTH_FUNCTIONAL_FOOD
    assert scope_conditions(path) == ["productCategory=HEALTH_FUNCTIONAL_FOOD"]
    assert not applies_to(path, "GENERAL_FOOD") and not applies_to(path, "CHILDREN_PREFERRED_FOOD")
    assert applies_to(path, "HEALTH_FUNCTIONAL_FOOD") and applies_to(path, None)


@pytest.mark.parametrize("path", [COMMON_LAW, GENERAL, CASEBOOK, None, ""])
def test_common_and_mixed_documents_apply_to_every_product(path):
    assert document_product_scope(path) is None and scope_conditions(path) == []
    for category in ("GENERAL_FOOD", "HEALTH_FUNCTIONAL_FOOD", "CHILDREN_PREFERRED_FOOD"):
        assert applies_to(path, category)


def test_demote_is_stable_partition_and_keeps_every_hit():
    hits = [SimpleNamespace(id=i, source_path=p) for i, p in
            enumerate([HFF_LAW, COMMON_LAW, HFF_NOTICE, CASEBOOK, GENERAL])]
    order = [h.id for h in demote_inapplicable(hits, "GENERAL_FOOD")]
    assert order == [1, 3, 4, 0, 2]
    assert [h.id for h in demote_inapplicable(hits, "HEALTH_FUNCTIONAL_FOOD")] == [0, 1, 2, 3, 4]
    assert [h.id for h in demote_inapplicable(hits, None)] == [0, 1, 2, 3, 4]
