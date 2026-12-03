from types import SimpleNamespace

import pytest

from src.retrieval.product_applicability import (
    HEALTH_FUNCTIONAL_FOOD, applies_to, demote_inapplicable, document_product_scope,
    is_judgment_provision, scope_conditions,
    is_judgment_search_candidate,
)

HFF_LAW = "data/data_parsing/law/건강기능식품에 관한 법률 시행규칙.json"
HFF_NOTICE = "data/data_parsing/01_건강기능식품/법령_고시/현재/표시기준/건강기능식품의 표시기준.json"
HFF_SPEC = "data/data_parsing/law/건강기능식품의+기준+및+규격+일부개정고시(제2026-43호,+2026.6.11.).json"
COMMON_LAW = "data/data_parsing/law/식품등의표시광고에관한법률_본문.json"
GENERAL = "data/data_parsing/02_일반식품/법령_고시/현재/표시기준/식품등의 표시기준_20260517기준.json"
CASEBOOK = "data/data_parsing/해설서, 사례/20220406_온라인_식품·건강기능식품·의약외품·화장품_분야_부당광고_사례집-웹게시용(표지수정).json"
DECREE = "data/data_parsing/law/식품등의표시광고에관한법률시행령.json"
NOTICE = "data/data_parsing/law/식품등의부당한표시또는광고의내용기준.json"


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


@pytest.mark.parametrize("path, chunk_id, expected", [
    (DECREE, "426e03491e10c123:B001:R003", True),
    (COMMON_LAW, "7d237411cc7cb62e:A008:P001:I003", True),
    (NOTICE, "bc579008458506dd:B001:R001", False),
    (NOTICE, "bc579008458506dd:A002", False),
    (NOTICE, "bc579008458506dd:A002:P001", True),
    (NOTICE, "e5b90c83fe342dd5:PG001:S0001", False),
])
def test_only_law_and_decree_provisions_are_prioritized(path, chunk_id, expected):
    assert is_judgment_provision(path, chunk_id) is expected


@pytest.mark.parametrize("chunk_id, expected", [
    ("426e03491e10c123:B001:R999", True),
    ("7d237411cc7cb62e:A008:P001:I999", True),
    ("bc579008458506dd:B001:R999", False),
    ("426e03491e10c123:B001", False),
    ("7d237411cc7cb62e:A008:P002:I999", False),
])
def test_judgment_search_candidate_is_exact_row_or_act_item(chunk_id, expected):
    assert is_judgment_search_candidate(chunk_id) is expected


def test_judgment_search_rows_match_indexed_annex_code_map():
    import json

    from src.data_chunking.chunk_store import TEXT_PATH
    from src.supervisor.violation_codes import load_annex1_codes

    subset = {row["chunk_id"] for line in TEXT_PATH.open(encoding="utf-8")
              if is_judgment_search_candidate((row := json.loads(line))["chunk_id"])}
    decree = {cid for cid in subset if cid.startswith("426e03491e10c123:")}
    assert len(subset) == 54 and len(decree) == 44
    assert decree <= load_annex1_codes().keys()
