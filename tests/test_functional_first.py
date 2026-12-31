import threading
from types import SimpleNamespace

from src.retrieval.bm25_retriever import SearchHit
from src.retrieval.search_evidence import (
    ANNEX1_R021, ANNEX1_R012, EvidenceSearchService, functional_first, strategy_version,
)


def rows(*ids):
    return [SimpleNamespace(chunk_id=cid) for cid in ids]


def test_functional_first_moves_r012_before_r021_and_preserves_other_order():
    items = rows("a", ANNEX1_R021, "b", ANNEX1_R012, "c")
    reordered = functional_first(items, "면역력을 챙기세요", "GENERAL_FOOD")
    assert [item.chunk_id for item in reordered] == ["a", ANNEX1_R012, ANNEX1_R021, "b", "c"]
    assert len(reordered) == len(items)
    assert {item.chunk_id for item in reordered} == {item.chunk_id for item in items}


def test_functional_first_moves_r012_even_when_appended_after_top_five():
    items = rows("a", "b", "c", "d", "e", ANNEX1_R021, ANNEX1_R012)
    assert [item.chunk_id for item in functional_first(items, "면역력을 챙기세요", "GENERAL_FOOD")][-2:] == [
        ANNEX1_R012, ANNEX1_R021,
    ]


def test_functional_first_keeps_body_change_and_health_functional_food_order():
    items = rows(ANNEX1_R021, "other", ANNEX1_R012)
    assert functional_first(items, "독소를 몸 밖으로 배출", "GENERAL_FOOD") is items
    assert functional_first(items, "면역력을 챙기세요", "HEALTH_FUNCTIONAL_FOOD") is items


def test_functional_first_keeps_order_when_either_row_missing_or_already_correct():
    ordered = rows(ANNEX1_R012, "other", ANNEX1_R021)
    missing = rows(ANNEX1_R021, "other")
    assert functional_first(ordered, "면역력을 챙기세요", "GENERAL_FOOD") is ordered
    assert functional_first(missing, "면역력을 챙기세요", "GENERAL_FOOD") is missing


def test_functional_first_option_is_called_from_final_search_path(monkeypatch):
    from src.retrieval import search_evidence as module

    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", True)
    monkeypatch.setattr(module, "hypothesis_queries", lambda *_: [])
    monkeypatch.setattr(module, "queries_v17", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(module, "rule_queries", lambda _text, expansions, *_args, **_kwargs: expansions)
    original_functional_first = module.functional_first
    calls = []

    def counting_functional_first(items, *args):
        calls.append(1)
        return original_functional_first(items, *args)

    monkeypatch.setattr(module, "functional_first", counting_functional_first)

    class Retriever:
        def search(self, _query, **_options):
            ids = ["other1", ANNEX1_R021, "other2", ANNEX1_R012, "other3"]
            return [SearchHit(rank, 1.0, cid, "item", "법령", "제1조", "law", None, cid)
                    for rank, cid in enumerate(ids, 1)]

    bundle = SimpleNamespace(retriever=Retriever(), encoder_lock=threading.RLock(), judgment_ids=frozenset(),
                             herbal=None, nutrients={}, item_headings={})
    parsed = SimpleNamespace(topK={"LEGAL_PROVISION": 5}, asOfDate="2026-12-03", datePolicy="IN_FORCE",
                             filters={}, requestId="test", claim=SimpleNamespace(text="면역력 강화에 좋은 차"),
                             product=SimpleNamespace(productCategory="GENERAL_FOOD", mainIngredients=[], title=""))
    service = EvidenceSearchService(legal_strategy="guarded_v18")
    service.noise_filter = frozenset()
    monkeypatch.setattr(service, "_recognized_functions", lambda _parsed: {"immune"})
    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", True)
    enabled = service._search_target(bundle, parsed, "LEGAL_PROVISION", parsed.claim.text)
    assert len(calls) == 1
    assert [item.chunk_id for item in enabled] == ["other1", ANNEX1_R012, ANNEX1_R021, "other2", "other3"]
    assert [item.rank for item in enabled] == [1, 2, 3, 4, 5]

    calls.clear()
    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", False)
    disabled = service._search_target(bundle, parsed, "LEGAL_PROVISION", parsed.claim.text)
    assert len(calls) == 0
    assert [item.chunk_id for item in disabled] == ["other1", ANNEX1_R021, "other2", ANNEX1_R012, "other3"]


def test_strategy_version_only_changes_when_option_is_enabled(monkeypatch):
    from src.retrieval import search_evidence as module

    monkeypatch.setattr(module, "RULE_MISREAD_FIX", False)  # 기본 켜짐인 다른 옵션의 표시가 섞이지 않게 끈다
    monkeypatch.setattr(module, "INGREDIENT_FUNCTIONAL", False)
    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", False)
    for name in ("SINGLE_INGREDIENT", "MEDICINE_INCLUSION", "EVIDENCE_NOTES"):  # 뒤에 붙는 다른 옵션의 표시가 섞이지 않게 끈다
        monkeypatch.setattr(module, name, False)
    baseline = strategy_version("guarded_v17_llm")
    baseline_v17 = strategy_version("guarded_v17")
    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", True)
    assert strategy_version("guarded_v17_llm") == baseline + "+functional-first-v1"
    assert strategy_version("guarded_v17") == baseline_v17
    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", False)
    assert strategy_version("guarded_v17_llm") == baseline


def test_ingredient_functional_version_combinations_and_v17_unchanged(monkeypatch):
    from src.retrieval import search_evidence as module

    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", False)
    monkeypatch.setattr(module, "RULE_MISREAD_FIX", False)
    monkeypatch.setattr(module, "INGREDIENT_FUNCTIONAL", False)
    for name in ("SINGLE_INGREDIENT", "MEDICINE_INCLUSION", "EVIDENCE_NOTES"):  # 뒤에 붙는 다른 옵션의 표시가 섞이지 않게 끈다
        monkeypatch.setattr(module, name, False)
    base = strategy_version("guarded_v17_llm")
    v17 = strategy_version("guarded_v17")
    assert strategy_version("guarded_v17_llm") == base
    assert strategy_version("guarded_v17") == v17

    monkeypatch.setattr(module, "INGREDIENT_FUNCTIONAL", True)
    assert strategy_version("guarded_v17_llm") == base + "+ingredient-functional-v1"
    assert strategy_version("guarded_v17") == v17

    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", True)
    assert strategy_version("guarded_v17_llm").endswith(
        "+functional-first-v1+ingredient-functional-v1"
    )
    monkeypatch.setattr(module, "RULE_MISREAD_FIX", True)
    assert strategy_version("guarded_v17_llm").endswith(
        "+functional-first-v1+rule-misread-v1+ingredient-functional-v1"
    )


def test_ingredient_functional_option_uses_search_target_and_appends_once(monkeypatch):
    import threading
    from types import SimpleNamespace
    from src.retrieval import search_evidence as module
    from src.retrieval.bm25_retriever import SearchHit
    from src.retrieval.legal_query_expansion import LegalQuery

    other_id = "426e03491e10c123:B001:R021"
    title = "law"
    path = "law.json"
    hits = {
        ANNEX1_R012: SearchHit(1, 1.0, ANNEX1_R012, "law", title, "3호", path, None, "r012"),
        other_id: SearchHit(2, 0.9, other_id, "law", title, "4호", path, None, "other"),
    }

    class Retriever:
        def search(self, _query, **_options):
            return [hits[other_id], hits[ANNEX1_R012]]

    monkeypatch.setattr(module, "RULE_MISREAD_FIX", True)
    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", False)
    monkeypatch.setattr(module, "rule_queries", lambda *_args, **_kwargs: [
        LegalQuery("ingredient_efficacy_confusion", "ingredient rule")
    ])
    monkeypatch.setattr(module, "queries_v17", lambda *_args, **_kwargs: [])

    service = EvidenceSearchService.__new__(EvidenceSearchService)
    service.legal_strategy = "guarded_v18"
    service.noise_filter = frozenset()
    service._recognized_functions = lambda _parsed: []
    service._notice_functions = lambda _bundle, _parsed: None
    service._product_conflict = lambda _hit, _parsed: False
    service._annex1_codes = {}
    service.graph = None
    service._derived_ranking = lambda *_args, **_kwargs: []

    bundle = SimpleNamespace(retriever=Retriever(), encoder_lock=threading.RLock(),
                             judgment_ids={ANNEX1_R012, other_id}, nutrients={}, herbal={}, item_headings={})
    parsed = SimpleNamespace(topK={"LEGAL_PROVISION": 5}, asOfDate="2026-12-23", datePolicy="IN_FORCE",
                             filters={}, requestId="test", claim=SimpleNamespace(text="claim"),
                             product=SimpleNamespace(productCategory="GENERAL_FOOD", mainIngredients=[], title=""))

    monkeypatch.setattr(module, "INGREDIENT_FUNCTIONAL", False)
    off = service._search_target(bundle, parsed, "LEGAL_PROVISION", "claim")
    assert ANNEX1_R012 not in [hit.chunk_id for hit in off]

    monkeypatch.setattr(module, "INGREDIENT_FUNCTIONAL", True)
    enabled = service._search_target(bundle, parsed, "LEGAL_PROVISION", "claim")
    enabled_ids = [hit.chunk_id for hit in enabled]
    assert enabled_ids[-1] == ANNEX1_R012
    assert enabled_ids.count(ANNEX1_R012) == 1

    parsed.product.productCategory = "HEALTH_FUNCTIONAL_FOOD"
    hff = service._search_target(bundle, parsed, "LEGAL_PROVISION", "claim")
    assert ANNEX1_R012 not in [hit.chunk_id for hit in hff]

    parsed.product.productCategory = "GENERAL_FOOD"
    monkeypatch.setattr(module, "rule_queries", lambda *_args, **_kwargs: [])
    no_rule = service._search_target(bundle, parsed, "LEGAL_PROVISION", "claim")
    assert ANNEX1_R012 not in [hit.chunk_id for hit in no_rule]

    # R012가 이미 있으면 다시 넣지 않고 순서도 그대로 둔다
    parsed.claim.text = "면역력 강화에 도움을 주는 차"
    monkeypatch.setattr(module, "rule_queries", lambda *_args, **_kwargs: [
        LegalQuery("ingredient_efficacy_confusion", "ingredient rule")
    ])
    monkeypatch.setattr(module, "INGREDIENT_FUNCTIONAL", False)
    before = service._search_target(bundle, parsed, "LEGAL_PROVISION", parsed.claim.text)
    monkeypatch.setattr(module, "INGREDIENT_FUNCTIONAL", True)
    after = service._search_target(bundle, parsed, "LEGAL_PROVISION", parsed.claim.text)
    assert [hit.chunk_id for hit in before].count(ANNEX1_R012) == 1
    assert [hit.chunk_id for hit in after] == [hit.chunk_id for hit in before]

def test_ingredient_functional_is_on_by_default_and_can_be_turned_off():
    from src.retrieval.search_evidence import ingredient_functional_enabled

    assert ingredient_functional_enabled({})
    assert ingredient_functional_enabled({"SEARCH_INGREDIENT_FUNCTIONAL": ""})
    assert ingredient_functional_enabled({"SEARCH_INGREDIENT_FUNCTIONAL": "on"})
    for value in ("off", " OFF ", "0", "false", "no"):
        assert not ingredient_functional_enabled({"SEARCH_INGREDIENT_FUNCTIONAL": value}), value
