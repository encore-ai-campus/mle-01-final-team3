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
    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", False)
    baseline = strategy_version("guarded_v17_llm")
    baseline_v17 = strategy_version("guarded_v17")
    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", True)
    assert strategy_version("guarded_v17_llm") == baseline + "+functional-first-v1"
    assert strategy_version("guarded_v17") == baseline_v17
    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", False)
    assert strategy_version("guarded_v17_llm") == baseline
