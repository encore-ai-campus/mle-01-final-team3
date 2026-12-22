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


def test_pgvector_needs_index_version(monkeypatch):
    monkeypatch.setenv(ENV_NAME, "pgvector")
    with pytest.raises(ValueError, match="색인 버전"):
        make_backend(np.eye(2, dtype=np.float32))


def test_vector_literal_round_trips_float32():
    from src.retrieval.vector_backend import vector_literal
    v = np.random.default_rng(1).normal(size=16).astype(np.float32)
    back = np.array(vector_literal(v)[1:-1].split(","), dtype=np.float32)
    assert np.array_equal(back, v)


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


@pytest.fixture
def pg_url():
    url = os.environ.get("AGENT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("pgvector 검사는 CI(AGENT_TEST_DATABASE_URL)에서만 돈다")
    psycopg2 = pytest.importorskip("psycopg2")
    url = url.replace("postgresql+psycopg2://", "postgresql://", 1)
    conn = psycopg2.connect(url)
    with conn, conn.cursor() as cur:
        # 팀 표 형식과 같다. 테스트 임베딩은 8차원이라 embedding만 차원을 고정하지 않는다.
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
        cur.execute("DROP TABLE IF EXISTS chunk_embeddings, dense_index_versions")
        cur.execute("""CREATE TABLE dense_index_versions (
            index_version text PRIMARY KEY, manifest jsonb NOT NULL, loaded_at timestamptz NOT NULL DEFAULT now())""")
        cur.execute("""CREATE TABLE chunk_embeddings (
            index_version text NOT NULL REFERENCES dense_index_versions, chunk_id text NOT NULL,
            embedding vector NOT NULL, PRIMARY KEY (index_version, chunk_id))""")
    conn.close()
    return url


def test_pgvector_search_matches_numpy(retrieval_corpus, pg_url, monkeypatch):
    """적재 스크립트로 올린 뒤 pgvector 검색 순위·점수가 numpy 검색과 같아야 한다."""
    from conftest import FakeEmbedder
    from scripts.load_pgvector_index import load
    from src.retrieval.dense_index import DenseRetriever, build_dense_index

    f = retrieval_corpus
    out = build_dense_index(embedder=FakeEmbedder(), **{k: v for k, v in f.items() if k != "chunks"})
    assert load(out, pg_url) == "loaded"
    assert load(out, pg_url) == "skipped"
    monkeypatch.setenv("AGENT_DATABASE_URL", pg_url)
    numpy_r = DenseRetriever.load(out, embedder=FakeEmbedder(), chunk_path=f["chunk_path"])
    monkeypatch.setenv(ENV_NAME, "pgvector")
    pg_r = DenseRetriever.load(out, embedder=FakeEmbedder(), chunk_path=f["chunk_path"])
    assert pg_r.vector_backend.name == "pgvector"
    option_sets = [{}, {"k": 2}, {"scope": "law"}, {"current_only": True},  # 전체·상위 일부·제외 목록
                   {"allowed_chunk_ids": {"z:1", "book:1"}}, {"allowed_chunk_ids": {"z:1"}}]  # 포함 목록
    for query in ("광고", "광고 표시 법령", "사례"):
        for options in option_sets:
            a, b = numpy_r.search(query, **options), pg_r.search(query, **options)
            assert [h.chunk_id for h in a] == [h.chunk_id for h in b], (query, options)
            assert np.allclose([h.score for h in a], [h.score for h in b], atol=1e-5)
        assert numpy_r.rank_of(query, ["z:1"])["z:1"]["rank"] == pg_r.rank_of(query, ["z:1"])["z:1"]["rank"]


def test_pgvector_rejects_unloaded_index(retrieval_corpus, pg_url, monkeypatch):
    from conftest import FakeEmbedder
    from src.retrieval.dense_index import DenseRetriever, build_dense_index

    f = retrieval_corpus
    out = build_dense_index(embedder=FakeEmbedder(), **{k: v for k, v in f.items() if k != "chunks"})
    monkeypatch.setenv("AGENT_DATABASE_URL", pg_url)
    monkeypatch.setenv(ENV_NAME, "pgvector")
    with pytest.raises(ValueError, match="적재되지 않은"):
        DenseRetriever.load(out, embedder=FakeEmbedder(), chunk_path=f["chunk_path"])


def test_pgvector_top_sends_shorter_candidate_list():
    """후보 조건은 포함·제외 목록 중 짧은 쪽을 SQL에 넣는다(DB 없이 SQL만 확인)."""
    from src.retrieval.vector_backend import PgvectorBackend

    backend = PgvectorBackend.__new__(PgvectorBackend)
    backend.chunk_ids = ["a", "b", "c", "d"]
    backend.positions = {c: i for i, c in enumerate(backend.chunk_ids)}
    backend.index_version = "v"
    calls = []
    backend._fetch = lambda sql, params: calls.append((sql, params)) or [("b", 0.5)]
    q = np.ones(2, dtype=np.float32) / np.sqrt(2)
    assert backend.top(q, [0, 1, 2, 3], 2) == [(1, np.float32(0.5))]
    backend.top(q, [1], 2)
    backend.top(q, [0, 1, 2], 2)
    assert "ANY" not in calls[0][0] and calls[0][1][-1] == 2
    assert "AND chunk_id = ANY" in calls[1][0] and calls[1][1][2] == ["b"]
    assert "NOT (chunk_id = ANY" in calls[2][0] and calls[2][1][2] == ["d"]
    assert all('COLLATE "C"' in sql for sql, _ in calls)


def test_same_text_sha_accepts_crlf_checkout(tmp_path):
    import hashlib
    from src.retrieval.dense_index import _same_text_sha

    path = tmp_path / "a.csv"
    path.write_bytes(b"a,b\r\n1,2\r\n")
    assert _same_text_sha(path, hashlib.sha256(b"a,b\n1,2\n").hexdigest())
    assert _same_text_sha(path, hashlib.sha256(b"a,b\r\n1,2\r\n").hexdigest())
    assert not _same_text_sha(path, hashlib.sha256(b"a,b\n1,3\n").hexdigest())


def test_pgvector_without_local_index_files(retrieval_corpus, pg_url):
    """적재 후 로컬 색인 폴더를 지워도 DB 적재본만으로 numpy와 같은 검색을 한다."""
    import shutil
    from conftest import FakeEmbedder
    from scripts.load_pgvector_index import load
    from src.retrieval.dense_index import DenseRetriever, build_dense_index

    f = retrieval_corpus
    out = build_dense_index(embedder=FakeEmbedder(), **{k: v for k, v in f.items() if k != "chunks"})
    numpy_r = DenseRetriever.load(out, embedder=FakeEmbedder(), chunk_path=f["chunk_path"])
    load(out, pg_url)
    shutil.rmtree(out)
    paths = {"chunk_path": f["chunk_path"], "registry_path": f["registry_path"], "status_path": f["status_path"]}
    pg_r = DenseRetriever.from_pgvector(None, embedder=FakeEmbedder(), url=pg_url, **paths)
    assert pg_r.meta["index_version"] == out.name and pg_r.embeddings is None
    for options in ({}, {"scope": "law"}, {"allowed_chunk_ids": {"z:1"}}):
        a, b = numpy_r.search("광고 표시", **options), pg_r.search("광고 표시", **options)
        assert [h.chunk_id for h in a] == [h.chunk_id for h in b]
    # body-v1 색인은 문서 상태 파일을 불러올 때 현재 파일로 읽는다(청킹 규칙 합의서 13절).
    # 상태가 바뀐 것만으로는 거부하지 않고, 형식이 깨진 파일은 읽을 때 거부한다.
    f["status_path"].write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="temporal metadata requires"):
        DenseRetriever.from_pgvector(out.name, embedder=FakeEmbedder(), url=pg_url, **paths)
