import numpy as np
import pytest


@pytest.mark.slow
def test_real_kure_normalized_semantics():
    from src.retrieval.embedder import SentenceTransformerEmbedder

    e = SentenceTransformerEmbedder(num_threads=8)
    vectors = e.encode_documents(["건강기능식품 오인 광고", "건강기능식품으로 인식할 우려가 있는 광고", "축산물 위생 점검 절차"])
    assert vectors.shape == (3, 1024)
    assert vectors.dtype == np.float32
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-3)
    assert vectors[0] @ vectors[1] > vectors[0] @ vectors[2]
    assert e.count_tokens("광고") > 0
