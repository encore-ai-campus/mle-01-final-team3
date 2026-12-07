"""벡터 백엔드 스위치와 CI pgvector 준비 상태 검사."""
import os

import numpy as np
import pytest

from src.retrieval.vector_backend import ENV_NAME, NumpyBackend, backend_name, make_backend


def test_default_backend_is_numpy(monkeypatch):
    monkeypatch.delenv(ENV_NAME, raising=False)
    assert backend_name() == "numpy"
    assert isinstance(make_backend(np.eye(2, dtype=np.float32)), NumpyBackend)


@pytest.mark.parametrize("value", ["numpy", " NumPy ", ""])
def test_numpy_aliases(value):
    assert backend_name({ENV_NAME: value}) == "numpy"


def test_unknown_backend_rejected():
    with pytest.raises(ValueError, match="지원하지 않습니다"):
        backend_name({ENV_NAME: "faiss"})


def test_pgvector_not_ready_yet(monkeypatch):
    monkeypatch.setenv(ENV_NAME, "pgvector")
    with pytest.raises(NotImplementedError, match="표 형식"):
        make_backend(np.eye(2, dtype=np.float32))


def test_numpy_scores_are_inner_products():
    vectors = np.array([[1, 0], [0, 1], [0.6, 0.8]], dtype=np.float32)
    scores = NumpyBackend(vectors).scores(np.array([0.6, 0.8], dtype=np.float32))
    assert np.allclose(scores, [0.6, 0.8, 1.0])


def test_pgvector_extension_matches_numpy_cosine():
    """CI의 pgvector 이미지에서 확장이 켜지고, 코사인 점수가 numpy 계산과 같은지 본다.

    공유 DB를 건드리지 않도록 AGENT_TEST_DATABASE_URL이 있을 때(CI)만 돈다.
    """
    url = os.environ.get("AGENT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("pgvector 검사는 CI(AGENT_TEST_DATABASE_URL)에서만 돈다")
    psycopg2 = pytest.importorskip("psycopg2")
    rng = np.random.default_rng(0)
    vectors = rng.normal(size=(20, 1024)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    query = vectors[3]
    expected = NumpyBackend(vectors).scores(query)
    literal = lambda v: "[" + ",".join(f"{x:.8f}" for x in v) + "]"
    conn = psycopg2.connect(url.replace("postgresql+psycopg2://", "postgresql://", 1))
    try:
        with conn, conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cur.execute("CREATE TEMP TABLE vec_check (i int, v vector(1024))")
            cur.executemany("INSERT INTO vec_check VALUES (%s, %s::vector)",
                            [(i, literal(v)) for i, v in enumerate(vectors)])
            cur.execute("SELECT i, 1 - (v <=> %s::vector) FROM vec_check ORDER BY v <=> %s::vector, i",
                        (literal(query), literal(query)))
            rows = cur.fetchall()
    finally:
        conn.close()
    assert [i for i, _ in rows] == sorted(range(20), key=lambda i: (-expected[i], i))
    assert np.allclose([s for _, s in rows], sorted(expected, reverse=True), atol=1e-5)
