import json

import numpy as np
import pytest

from conftest import FakeEmbedder


def build(fixture, **kw):
    from src.retrieval.dense_index import build_dense_index
    return build_dense_index(embedder=FakeEmbedder(), **{k: v for k, v in fixture.items() if k != "chunks"}, **kw)


def test_build_load_search_and_metadata_snapshot(retrieval_corpus):
    from src.retrieval.dense_index import DenseRetriever
    from src.retrieval.bm25_retriever import BM25Retriever

    f = retrieval_corpus
    # 예전 file-v0 색인은 상태 파일을 색인 폴더에 복사해 두고 그것만 쓴다(아래 "changed live metadata").
    # body-v1(기본)은 tests/test_chunk_dates_separation.py 에서 검사한다.
    out = build(f, shard_size=2, identity="file-v0")
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["corpus"]["chunk_count"] == 4
    assert len(manifest["embeddings_sha256"]) == 64
    assert manifest["truncated_count"] == 0
    r = DenseRetriever.load(out, embedder=FakeEmbedder(), chunk_path=f["chunk_path"])
    kw = {"as_of_date": "2026-12-01", "date_policy": "IN_FORCE"}
    assert r.scope_size("law", **kw) == 1
    assert r.search("광고 표시 법령", scope="law", **kw)[0].chunk_id == "z:1"
    assert r.search("광고", scope="reference")[0].text == "광고 사례 😀"
    assert r.rank_of("광고", ["old:1", "missing"], **kw) == {"old:1": None, "missing": None}
    assert r.scope_size("all", current_only=True) == 2
    f["status_path"].write_text("changed live metadata", encoding="utf-8")
    again = DenseRetriever.load(out, embedder=FakeEmbedder(), chunk_path=f["chunk_path"])
    assert again.scope_size("law", **kw) == 1
    bm = BM25Retriever.from_chunks(r.chunks, statuses=r.statuses, temporal_metadata=r.temporal_metadata)
    assert bm.scope_size("all", **kw) == r.scope_size("all", **kw)
    assert [h.chunk_id for h in r.search("광고")] == [h.chunk_id for h in r.search("광고")]
    with pytest.raises(ValueError):
        r.search("", scope="invalid")
    with pytest.raises(ValueError):
        r.search("광고", k=-1)


def test_exact_cosine_and_chunk_id_tie_order(retrieval_corpus):
    from src.retrieval.dense_index import DenseRetriever
    f = retrieval_corpus
    vectors = np.zeros((4, 8), dtype=np.float32)
    q = FakeEmbedder().encode_query("광고")
    vectors[:] = q
    r = DenseRetriever(f["chunks"], vectors, FakeEmbedder(), {})
    assert [h.chunk_id for h in r.search("광고")] == ["book:1", "next:1", "old:1", "z:1"]
    assert r.search("광고")[0].score == pytest.approx(1.0)


def test_corrupt_or_missing_index_never_falls_back(retrieval_corpus):
    from src.retrieval.dense_index import DenseRetriever
    f = retrieval_corpus
    out = build(f)
    kw = {"embedder": FakeEmbedder(), "chunk_path": f["chunk_path"]}
    assert DenseRetriever.by_version(out.name, f["out_root"], **kw).meta["index_version"] == out.name
    with pytest.raises(FileNotFoundError):
        DenseRetriever.by_version("missing", f["out_root"], **kw)
    with pytest.raises(ValueError):
        DenseRetriever.by_version("../escape", f["out_root"], **kw)
    (out / "document_status.csv").write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError, match="metadata"):
        DenseRetriever.load(out, **kw)


def test_changed_corpus_and_model_are_rejected(retrieval_corpus):
    from src.retrieval.dense_index import DenseRetriever
    f = retrieval_corpus
    out = build(f)
    wrong = FakeEmbedder()
    wrong.max_seq_length = 32
    with pytest.raises(ValueError, match="model"):
        DenseRetriever.load(out, embedder=wrong, chunk_path=f["chunk_path"])
    f["chunk_path"].write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="청크"):
        DenseRetriever.load(out, embedder=FakeEmbedder(), chunk_path=f["chunk_path"])


def test_interrupted_build_resumes_and_is_bit_identical(retrieval_corpus):
    from src.retrieval.dense_index import build_dense_index
    f = retrieval_corpus
    class Interrupted(FakeEmbedder):
        calls = 0
        def encode_documents(self, texts, batch_size=32):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("interrupted")
            return super().encode_documents(texts, batch_size)
    kw = {k: v for k, v in f.items() if k != "chunks"}
    with pytest.raises(RuntimeError, match="interrupted"):
        build_dense_index(embedder=Interrupted(), shard_size=2, **kw)
    first = next(f["out_root"].glob("*/shards/shard_00000.npy"))
    timestamp = first.stat().st_mtime_ns
    out = build(f, shard_size=2)
    assert first.stat().st_mtime_ns == timestamp
    other = build_dense_index(embedder=FakeEmbedder(), shard_size=2, **(kw | {"out_root": f["out_root"].parent / "fresh"}))
    assert np.array_equal(np.load(out / "embeddings.npy"), np.load(other / "embeddings.npy"))


def test_same_size_subsets_and_model_configs_have_distinct_identity(retrieval_corpus):
    from src.retrieval.dense_index import build_dense_index
    f = retrieval_corpus
    a = build(f, chunk_ids=["z:1", "old:1"])
    b = build(f, chunk_ids=["next:1", "book:1"])
    assert a != b
    kw = {k: v for k, v in f.items() if k != "chunks"}
    short = FakeEmbedder()
    short.max_seq_length = 16
    c = build_dense_index(embedder=short, **kw)
    assert c != build(f)
    assert json.loads((c / "manifest.json").read_text())["truncated_count"] > 0


def test_latest_excludes_smoke_and_incomplete_indexes(retrieval_corpus):
    from src.retrieval.dense_index import DenseRetriever
    f = retrieval_corpus
    out = build(f)
    build(f, limit=2)
    (f["out_root"] / "incomplete").mkdir()
    assert DenseRetriever.latest(f["out_root"], embedder=FakeEmbedder(), chunk_path=f["chunk_path"]).meta["index_version"] == out.name


def test_resume_different_shard_size_and_corrupt_checkpoint(retrieval_corpus):
    from src.retrieval.dense_index import build_dense_index
    f = retrieval_corpus
    class Interrupted(FakeEmbedder):
        calls = 0
        def encode_documents(self, texts, batch_size=32):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("interrupted")
            return super().encode_documents(texts, batch_size)
    kw = {k: v for k, v in f.items() if k != "chunks"}
    with pytest.raises(RuntimeError):
        build_dense_index(embedder=Interrupted(), shard_size=2, **kw)
    shard = next(f["out_root"].glob("*/shards/shard_00000.npy"))
    shard.write_bytes(b"corrupt")
    out = build(f, shard_size=3)
    fresh = build_dense_index(embedder=FakeEmbedder(), shard_size=3, **(kw | {"out_root": f["out_root"].parent / "fresh"}))
    assert np.array_equal(np.load(out / "embeddings.npy"), np.load(fresh / "embeddings.npy"))


def test_tampered_vector_or_id_file_is_rejected(retrieval_corpus):
    from src.retrieval.dense_index import DenseRetriever
    f = retrieval_corpus
    out = build(f)
    (out / "chunk_ids.json").write_text('["book:1", "next:1", "old:1", "z:1"]', encoding="utf-8")
    with pytest.raises(ValueError, match="hash"):
        DenseRetriever.load(out, embedder=FakeEmbedder(), chunk_path=f["chunk_path"])


def test_manifest_cannot_change_model_under_pinned_version(retrieval_corpus):
    from src.retrieval.dense_index import DenseRetriever
    f = retrieval_corpus
    out = build(f)
    path = out / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["model"]["max_seq_length"] = 32
    path.write_text(json.dumps(manifest), encoding="utf-8")
    changed = FakeEmbedder()
    changed.max_seq_length = 32
    with pytest.raises(ValueError, match="identity"):
        DenseRetriever.load(out, embedder=changed, chunk_path=f["chunk_path"])


def test_resume_preserves_cumulative_encode_time(retrieval_corpus, monkeypatch):
    from src.retrieval import dense_index as di
    f = retrieval_corpus
    class Timed(FakeEmbedder):
        calls = 0
        def encode_documents(self, texts, batch_size=32):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("interrupted")
            return super().encode_documents(texts, batch_size)
    ticks = iter(range(1000))
    monkeypatch.setattr(di.time, "perf_counter", lambda: next(ticks))
    kw = {k:v for k,v in f.items() if k != "chunks"}
    with pytest.raises(RuntimeError):
        di.build_dense_index(embedder=Timed(), shard_size=2, **kw)
    out = build(f, shard_size=2)
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["build"]["encoded_chunk_count"] == 4
    assert manifest["build"]["encoding_seconds"] >= 2
