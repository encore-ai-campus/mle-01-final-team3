import pytest

from conftest import FakeEmbedder
from src.retrieval.bm25_retriever import BM25Retriever, SearchHit


def hit(cid, rank, score):
    return SearchHit(rank, score, cid, "item", "법령", "제8조", "law.json", 1, "광고")


def test_rrf_hand_calculated_ranks_components_and_ties():
    from src.retrieval.fusion import rrf_fuse

    hits = rrf_fuse({"bm25": [hit("b", 1, 10), hit("a", 2, 5)],
                     "dense": [hit("a", 1, 0.9), hit("c", 2, 0.8)]})
    assert [h.chunk_id for h in hits] == ["a", "b", "c"]
    assert hits[0].score == pytest.approx(1/61 + 1/62)
    assert hits[0].components == {"bm25": {"rank": 2, "score": 5}, "dense": {"rank": 1, "score": 0.9}}
    assert [h.rank for h in hits] == [1, 2, 3]
    tied = rrf_fuse({"bm25": [hit("z", 1, 5)], "dense": [hit("a", 1, 1)]})
    assert [h.chunk_id for h in tied] == ["a", "z"]


def test_fused_snapshot_filters_and_mismatch_rejection(retrieval_corpus):
    from src.retrieval.dense_index import DenseRetriever, build_dense_index
    from src.retrieval.fusion import FusedRetriever

    f = retrieval_corpus
    out = build_dense_index(embedder=FakeEmbedder(), **{k:v for k,v in f.items() if k != "chunks"})
    dense = DenseRetriever.load(out, embedder=FakeEmbedder(), chunk_path=f["chunk_path"])
    fused = FusedRetriever.from_dense(dense)
    kw = {"as_of_date": "2026-12-01", "date_policy": "FUTURE_PRECHECK"}
    assert fused.scope_size("law", **kw) == 2
    assert {h.chunk_id for h in fused.search("광고", scope="law", **kw)} == {"z:1", "next:1"}
    assert fused.rank_of("광고", ["old:1"], **kw) == {"old:1": None}
    assert [h.chunk_id for h in fused.search("광고", scope="law", allowed_chunk_ids={"next:1"}, **kw)] == ["next:1"]
    assert fused.search("광고", scope="law", allowed_chunk_ids={"next:1"},
                        as_of_date="2026-12-01", date_policy="IN_FORCE") == []
    mismatch = BM25Retriever.from_chunks(dense.chunks[:-1])
    with pytest.raises(ValueError, match="chunk"):
        FusedRetriever(mismatch, dense)
    wrong_metadata = BM25Retriever.from_chunks(dense.chunks, statuses={"z": "past"})
    with pytest.raises(ValueError, match="metadata"):
        FusedRetriever(wrong_metadata, dense)


def test_fusion_does_not_mutate_original_hits():
    from src.retrieval.fusion import rrf_fuse
    original = hit("a", 5, 20)
    result = rrf_fuse({"bm25": [original]})
    assert original.rank == 5 and original.score == 20 and original.components is None
    assert result[0].rank == 1


def test_subset_bm25_preserves_full_corpus_article_context(retrieval_corpus):
    import json
    from src.retrieval.dense_index import build_dense_index, DenseRetriever
    from src.retrieval.fusion import FusedRetriever
    f = retrieval_corpus
    rows = [dict(f["chunks"][0], chunk_id="z:A001", chunk_type="article", text="UNIQUE ARTICLE HEADING"),
            dict(f["chunks"][0], chunk_id="z:A001:P001", chunk_type="paragraph", text="본문")]
    f["chunk_path"].write_text("\n".join(json.dumps(c) for c in rows), encoding="utf-8")
    out = build_dense_index(embedder=FakeEmbedder(), chunk_ids=["z:A001:P001"],
                            **{k:v for k,v in f.items() if k != "chunks"})
    dense = DenseRetriever.load(out, embedder=FakeEmbedder(), chunk_path=f["chunk_path"])
    fused = FusedRetriever.from_dense(dense)
    assert "unique" in fused.bm25.bm25_tokens[0]
