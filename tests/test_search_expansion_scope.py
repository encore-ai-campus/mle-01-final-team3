import threading
from types import SimpleNamespace

from src.retrieval.bm25_retriever import SearchHit
from src.retrieval.legal_query_expansion import LegalQuery
from src.retrieval.search_evidence import EvidenceSearchService


def hit(cid):
    return SearchHit(1, 1.0, cid, "item", "법령", "제8조", "data/data_parsing/law/x.json", None, cid)


def test_derived_query_searches_only_judgment_subset(monkeypatch):
    from src.retrieval import search_evidence as module

    monkeypatch.setattr(module, "legal_queries", lambda *_: [LegalQuery("test_rule", "derived")])
    calls = []

    class Retriever:
        def search(self, query, **options):
            restricted = "allowed_chunk_ids" in options
            calls.append((query, restricted))
            if restricted:
                return [hit("judgment")]
            return [hit("a"), hit("b")] if query == "original" else [hit("unexpected")]

    bundle = SimpleNamespace(retriever=Retriever(), encoder_lock=threading.RLock(),
                             judgment_ids=frozenset({"judgment"}))
    parsed = SimpleNamespace(topK={"LEGAL_PROVISION": 2}, asOfDate="2026-12-03",
                             datePolicy="IN_FORCE", filters={}, requestId="test",
                             claim=SimpleNamespace(text="original"),
                             product=SimpleNamespace(productCategory="GENERAL_FOOD"))
    result = EvidenceSearchService()._search_target(bundle, parsed, "LEGAL_PROVISION", "original")
    assert [h.chunk_id for h in result] == ["a", "b"]
    assert calls == [("original", False), ("original", True), ("derived", True)]


def test_guarded_strategy_filters_r012_by_clause_and_ad_copy(monkeypatch):
    from src.retrieval import search_evidence as module

    r012 = "426e03491e10c123:B001:R012"
    monkeypatch.setattr(module, "hypothesis_queries", lambda *_: [])

    class Retriever:
        def search(self, _query, **_options):
            return [hit(r012), hit("other")]

    bundle = SimpleNamespace(retriever=Retriever(), encoder_lock=threading.RLock(),
                             judgment_ids=frozenset({r012, "other"}))
    service = EvidenceSearchService(legal_strategy="guarded_v8")
    for category, text, present in [
        ("HEALTH_FUNCTIONAL_FOOD", "면역력 강화", False),
        ("GENERAL_FOOD", "바삭한 과자", False),
        ("GENERAL_FOOD", "면역력 강화", True),
        (None, "제품군 미확인", True),
    ]:
        parsed = SimpleNamespace(topK={"LEGAL_PROVISION": 2}, asOfDate="2026-12-03",
                                 datePolicy="IN_FORCE", filters={}, requestId="test",
                                 claim=SimpleNamespace(text=text),
                                 product=SimpleNamespace(productCategory=category))
        ids = [item.chunk_id for item in service._search_target(
            bundle, parsed, "LEGAL_PROVISION", text)]
        assert (r012 in ids) is present
