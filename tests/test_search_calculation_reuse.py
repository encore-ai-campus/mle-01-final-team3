"""같은 조건의 후보 고르기와 같은 문장의 숫자 변환을 다시 계산하지 않는지, 재사용해도 결과가 같은지 확인한다."""
import sys
from types import SimpleNamespace

import numpy as np

from src.retrieval import bm25_retriever, index_exclusions
from src.retrieval.bm25_retriever import cached_candidate_indices, candidate_indices
from src.retrieval.embedder import SentenceTransformerEmbedder

CHUNKS = [{"document_id": "now", "chunk_id": "now:1", "chunk_type": "item", "source_path": "data/data_parsing/law/now.json"},
          {"document_id": "next", "chunk_id": "next:1", "chunk_type": "item", "source_path": "data/data_parsing/law/next.json"}]
PERIODS = {"now": {"effective_from": "2020-01-01", "effective_to": "", "validity_verified": True},
           "next": {"effective_from": "2028-01-01", "effective_to": "", "validity_verified": True}}


def pick(saved, day="2026-12-22", policy="IN_FORCE", scope="law"):
    return cached_candidate_indices(saved, CHUNKS, {}, scope, temporal_metadata=PERIODS, as_of_date=day, date_policy=policy)


def count_calls(monkeypatch):
    calls = []

    def counted(*args, **kwargs):
        calls.append(1)
        return candidate_indices(*args, **kwargs)
    monkeypatch.setattr(bm25_retriever, "candidate_indices", counted)
    return calls


def test_same_condition_is_calculated_once_and_result_can_be_edited(monkeypatch):
    calls, saved = count_calls(monkeypatch), {}
    first = pick(saved)
    first.append(99)
    assert pick(saved) == [0]
    assert len(calls) == 1


def test_different_date_policy_and_exclusions_are_calculated_again(monkeypatch):
    calls, saved = count_calls(monkeypatch), {}
    assert pick(saved) == [0]
    assert pick(saved, policy="FUTURE_PRECHECK") == [0, 1]
    assert pick(saved, day="2028-02-01") == [0, 1]
    monkeypatch.setattr(index_exclusions, "excluded_ids", lambda *a, **k: frozenset({"now"}))
    assert pick(saved) == []
    assert len(calls) == 4


def test_saved_candidates_do_not_grow_without_limit():
    saved = {}
    for day in range(1, 29):
        assert pick(saved, day=f"2026-12-{day:02d}") == [0]
    assert len(saved) <= bm25_retriever.MAX_SAVED_CANDIDATES


def test_same_query_is_encoded_once_and_vector_can_be_edited(monkeypatch):
    encoded = []

    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        def get_sentence_embedding_dimension(self):
            return 1024

        def encode(self, texts, **kwargs):
            encoded.extend(texts)
            return np.full((len(texts), 1024), len(texts[0]), dtype=np.float32)
    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=FakeModel))
    embedder = SentenceTransformerEmbedder()
    vector = embedder.encode_query("광고")
    vector[:] = 0
    assert embedder.encode_query("광고")[0] == 2
    assert embedder.encode_query("다른 광고")[0] == 5
    assert encoded == ["광고", "다른 광고"]
