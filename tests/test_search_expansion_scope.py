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


def test_guarded_strategy_drops_act_item3_for_health_functional_food(monkeypatch):
    """revw_012: 건강기능식품 건에 법 제8조제1항제3호(건강기능식품이 아닌 것…) 근거가 넘어가면 안 된다."""
    from src.retrieval import search_evidence as module

    item3 = "7d237411cc7cb62e:A008:P001:I003"
    item5 = "7d237411cc7cb62e:A008:P001:I005"

    def act(cid, item):
        return SearchHit(1, 1.0, cid, "item", "식품 등의 표시ㆍ광고에 관한 법률",
                         f"제8조 제1항 제{item}호", "data/data_parsing/law/x.json", None, cid)

    monkeypatch.setattr(module, "hypothesis_queries", lambda *_: [])

    class Retriever:
        def search(self, _query, **_options):
            return [act(item3, 3), act(item5, 5)]

    bundle = SimpleNamespace(retriever=Retriever(), encoder_lock=threading.RLock(),
                             judgment_ids=frozenset({item3, item5}))
    service = EvidenceSearchService(legal_strategy="guarded_v8")
    for category, present in [("HEALTH_FUNCTIONAL_FOOD", False), ("GENERAL_FOOD", True), (None, True)]:
        parsed = SimpleNamespace(topK={"LEGAL_PROVISION": 2}, asOfDate="2026-12-03",
                                 datePolicy="IN_FORCE", filters={}, requestId="test",
                                 claim=SimpleNamespace(text="저당으로 만든 에너지바로 건강하게 즐겨보세요!"),
                                 product=SimpleNamespace(productCategory=category))
        ids = [item.chunk_id for item in service._search_target(
            bundle, parsed, "LEGAL_PROVISION", parsed.claim.text)]
        assert (item3 in ids) is present
        assert item5 in ids
