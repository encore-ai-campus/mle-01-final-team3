from types import SimpleNamespace

from scripts.diagnose_annex1_recall import observed_stages, stages
from src.retrieval.bm25_retriever import SearchHit


def test_observed_stages_use_returned_law_without_searching_again():
    laws = [SimpleNamespace(chunk_id="law:a"), SimpleNamespace(chunk_id="law:b")]
    result = observed_stages(laws, ["law:b", "law:missing"])
    assert result["gold"] == {"law:b": {"final": 2}, "law:missing": {"final": None}}
    assert result["final_top"] == [{"chunk_id": "law:a"}, {"chunk_id": "law:b"}]


def test_stage_trace_ranks_directly_within_judgment_candidates(monkeypatch):
    from scripts import diagnose_annex1_recall as diagnosis

    monkeypatch.setattr(diagnosis, "legal_queries", lambda *_: [])
    calls = []

    class Retriever:
        def search(self, query, **options):
            calls.append((options["k"], options.get("allowed_chunk_ids")))
            cid = "judgment" if "allowed_chunk_ids" in options else "ordinary"
            return [SearchHit(1, 1.0, cid, "item", "법령", "제8조",
                              "data/data_parsing/law/x.json", None, cid)]

    bundle = SimpleNamespace(retriever=Retriever(), judgment_ids=frozenset({"judgment"}))
    row = {"text": "광고", "productCategory": "GENERAL_FOOD", "asOfDate": "2026-12-03"}
    result = stages(bundle, row, ["judgment"], subset_depth=14000, annex1_codes={})
    assert calls == [(100, None), (1, frozenset({"judgment"}))]
    assert result["gold"]["judgment"]["subset"] == 1
    assert result["gold"]["judgment"]["final"] is None
