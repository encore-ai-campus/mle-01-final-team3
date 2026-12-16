"""Dense 검색의 점수 계산 방식(벡터 백엔드)을 고른다.

DENSE_VECTOR_BACKEND=numpy     (기본) 메모리의 embeddings.npy와 전수 내적
DENSE_VECTOR_BACKEND=pgvector  Agent DB(AGENT_DATABASE_URL)의 chunk_embeddings 표에서 전수 코사인.
                               search()는 DB에서 상위 k개만 받고(top), rank_of()는 전체 점수를 받는다(scores)

백엔드는 질의 벡터를 받아 색인 청크 순서와 같은 길이의 코사인 점수 배열을 돌려준다.
pgvector 표는 scripts/load_pgvector_index.py로 채운다. 표 형식:
  dense_index_versions(index_version PK, manifest jsonb, loaded_at)
  chunk_embeddings(index_version, chunk_id, embedding vector(1024), PK(index_version, chunk_id))
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Mapping, Protocol, Sequence

import numpy as np

ENV_NAME = "DENSE_VECTOR_BACKEND"
URL_ENV = "AGENT_DATABASE_URL"
BACKENDS = ("numpy", "pgvector")
ROOT = Path(__file__).resolve().parents[2]


class VectorBackend(Protocol):
    name: str

    def scores(self, query_vector: np.ndarray) -> np.ndarray: ...


class NumpyBackend:
    name = "numpy"

    def __init__(self, embeddings: np.ndarray):
        self.embeddings = embeddings

    def scores(self, query_vector):
        return self.embeddings @ query_vector


def vector_literal(vector) -> str:
    """pgvector 텍스트 표기. float32를 손실 없이 되돌릴 수 있게 유효숫자 9자리."""
    return "[" + ",".join(f"{x:.9g}" for x in np.asarray(vector, dtype=np.float32)) + "]"


def agent_database_url(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    url = env.get(URL_ENV)
    if not url and env is os.environ:
        from dotenv import dotenv_values
        url = dotenv_values(ROOT / ".env").get(URL_ENV)
    if not url:
        raise RuntimeError(f"{ENV_NAME}=pgvector에는 {URL_ENV}(Agent DB 주소)가 필요합니다.")
    return url.replace("postgresql+psycopg2://", "postgresql://", 1)


# fetch_manifest()가 쓴 연결. PgvectorBackend가 이어받아 같은 DB에 두 번 연결하지 않는다 (공유 DB는 연결에만 1초쯤 걸린다)
_spare: dict[str, object] = {}


class PgvectorBackend:
    """Agent DB의 한 적재 버전에서 모든 청크의 코사인 점수를 받아 온다(전수 검색, numpy와 같은 결과)."""
    name = "pgvector"

    def __init__(self, index_version: str, chunk_ids: Sequence[str], url: str | None = None):
        import psycopg2

        self._psycopg2 = psycopg2
        self.index_version = index_version
        self.chunk_ids = list(chunk_ids)
        self.positions = {cid: i for i, cid in enumerate(self.chunk_ids)}
        self.url = url or agent_database_url()
        self._lock = threading.Lock()
        self._conn = _spare.pop(self.url, None)
        if not self._fetch("SELECT 1 FROM dense_index_versions WHERE index_version = %s", (index_version,)):
            raise ValueError(f"pgvector에 적재되지 않은 색인입니다: {index_version}. "
                             "scripts/load_pgvector_index.py로 먼저 적재하세요.")
        rows = self._fetch("SELECT chunk_id FROM chunk_embeddings WHERE index_version = %s", (index_version,))
        stored = {row[0] for row in rows}
        if stored != set(self.positions):
            raise ValueError(f"pgvector 적재 내용이 색인 청크와 다릅니다: 저장 {len(stored)}개, 색인 {len(self.positions)}개")

    @staticmethod
    def stored_chunk_ids(index_version: str, url: str | None = None) -> set[str]:
        import psycopg2

        conn = psycopg2.connect(url or agent_database_url())
        try:
            with conn, conn.cursor() as cur:
                cur.execute("SELECT chunk_id FROM chunk_embeddings WHERE index_version = %s", (index_version,))
                return {row[0] for row in cur.fetchall()}
        finally:
            conn.close()

    def _cursor(self):
        if self._conn is None or self._conn.closed:
            self._conn = self._psycopg2.connect(self.url)
            self._conn.autocommit = True
        return self._conn.cursor()

    def _fetch(self, sql, params):
        with self._lock:
            try:
                with self._cursor() as cur:
                    cur.execute(sql, params)
                    return cur.fetchall()
            except (self._psycopg2.OperationalError, self._psycopg2.InterfaceError):
                self._conn = None  # 끊긴 연결은 한 번만 다시 연결한다.
                with self._cursor() as cur:
                    cur.execute(sql, params)
                    return cur.fetchall()

    def top(self, query_vector, candidates: Sequence[int], k: int) -> list[tuple[int, float]]:
        """후보(색인 위치) 중 코사인 점수 상위 k개를 DB에서 받아 (위치, 점수)로 돌려준다.

        numpy 경로와 같은 순서가 되도록 동점은 chunk_id 코드포인트 순(COLLATE "C")으로 정렬한다.
        후보 조건은 포함 목록과 제외 목록 중 짧은 쪽을 보낸다.
        """
        ids = self.chunk_ids
        q = vector_literal(query_vector)
        where, params = "index_version = %s", [q, self.index_version]
        if len(candidates) < len(ids):
            chosen = set(candidates)
            if len(chosen) <= len(ids) - len(chosen):
                where += " AND chunk_id = ANY(%s)"
                params.append([ids[i] for i in sorted(chosen)])
            else:
                where += " AND NOT (chunk_id = ANY(%s))"
                params.append([cid for i, cid in enumerate(ids) if i not in chosen])
        sql = (f"SELECT chunk_id, 1 - (embedding <=> %s::vector) FROM chunk_embeddings WHERE {where} "
               f"ORDER BY embedding <=> %s::vector, chunk_id COLLATE \"C\" LIMIT %s")
        rows = self._fetch(sql, (*params, q, k))
        return [(self.positions[cid], np.float32(score)) for cid, score in rows]

    def scores(self, query_vector):
        sql = ("SELECT chunk_id, 1 - (embedding <=> %s::vector) FROM chunk_embeddings "
               "WHERE index_version = %s")
        rows = self._fetch(sql, (vector_literal(query_vector), self.index_version))
        out = np.full(len(self.positions), -np.inf, dtype=np.float32)
        for chunk_id, score in rows:
            out[self.positions[chunk_id]] = score
        if len(rows) != len(self.positions):
            raise RuntimeError("pgvector 점수 개수가 색인 청크 수와 다릅니다")
        return out


def fetch_manifest(index_version: str | None = None, url: str | None = None) -> dict:
    """Agent DB에 적재된 색인의 manifest. 버전을 주지 않으면 가장 최근에 적재한 것."""
    import psycopg2

    url = url or agent_database_url()
    conn = psycopg2.connect(url)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            if index_version is None:
                cur.execute("SELECT index_version, manifest FROM dense_index_versions "
                            "ORDER BY loaded_at DESC, index_version DESC LIMIT 1")
            else:
                cur.execute("SELECT index_version, manifest FROM dense_index_versions WHERE index_version = %s",
                            (index_version,))
            row = cur.fetchone()
    except Exception:
        conn.close()
        raise
    old = _spare.pop(url, None)
    if old is not None:
        old.close()
    _spare[url] = conn
    if row is None:
        raise FileNotFoundError(f"INDEX_NOT_FOUND: pgvector에 적재된 색인이 없습니다: {index_version or '(최신)'}")
    version, manifest = row
    manifest = json.loads(manifest) if isinstance(manifest, str) else manifest
    if manifest.get("index_version") != version:
        raise ValueError("pgvector의 index_version과 manifest가 다릅니다")
    return manifest


def backend_name(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    name = (env.get(ENV_NAME) or "numpy").strip().lower()
    if name not in BACKENDS:
        raise ValueError(f"{ENV_NAME}={name!r}는 지원하지 않습니다. {'/'.join(BACKENDS)} 중 하나를 쓰세요.")
    return name


def make_backend(embeddings: np.ndarray, name: str | None = None, *, index_version: str | None = None,
                 chunk_ids: Sequence[str] | None = None) -> VectorBackend:
    name = backend_name() if name is None else backend_name({ENV_NAME: name})
    if name == "pgvector":
        if not index_version or chunk_ids is None:
            raise ValueError("pgvector 백엔드는 색인 버전(manifest)이 있는 색인에서만 쓸 수 있습니다.")
        return PgvectorBackend(index_version, chunk_ids)
    return NumpyBackend(embeddings)
