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
