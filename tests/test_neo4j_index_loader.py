import json

import numpy as np
import pytest

from conftest import FakeEmbedder
from scripts.load_neo4j_retrieval_index import publish, read_snapshot
from src.retrieval.dense_index import build_dense_index
from src.retrieval.neo4j_cypher_retriever import snapshot_fingerprint


def test_loader_rejects_corrupt_vectors_before_database_access(retrieval_corpus):
    f = retrieval_corpus
    out = build_dense_index(embedder=FakeEmbedder(), **{k:v for k,v in f.items() if k != "chunks"})
    meta, ids, vectors = read_snapshot(out)
    assert len(ids) == 4 and vectors.shape == (4, 8)
    (out / "embeddings.npy").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="hash mismatch"):
        read_snapshot(out)


def test_loader_refuses_same_version_different_manifest():
    from types import SimpleNamespace
    class Driver:
        def execute_query(self, query, **kwargs):
            rows = [{"fingerprint":"another", "ready":True}] if query.startswith("MATCH") else []
            return SimpleNamespace(records=rows)
    with pytest.raises(ValueError, match="overwrite"):
        publish(Driver(), "test", {"index_version":"v", "model":{}, "corpus":{}, "metadata":{},
            "selection_sha256":"s", "embeddings_sha256":"e", "chunk_ids_sha256":"c", "index_text_format":"x"},
            ["a"], np.array([[1.0]]))
