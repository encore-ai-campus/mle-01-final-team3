"""GraphRAG 1단계: 검색된 법령 조항에서 같은 위반 유형의 짝 조항을 그래프로 찾는다.

그래프 경로: (ViolationType)-[:DEFINED_BY]->(LegalProvision {source_chunk_id})
- 시행령 별표 1 행(위반 유형 하나) → 같은 유형을 정의하는 법 제8조제1항 해당 호
- 법 제8조제1항 호 → 그 호의 위반 유형이 하나일 때만 별표 1 행 (제5호처럼 유형이 여럿이면 확장하지 않는다)

짝 조항은 벡터 검색 결과를 대신하지 않고 뒤에 덧붙는다. 그래프 조회 실패·지연은 검색 실패가 아니다:
확장 없이 벡터 결과만 돌려주고, 잠시(cooldown) 그래프 조회를 쉰다.

설정(환경 변수):
- SEARCH_GRAPH_EXPANSION=off   그래프 확장을 끈다
- SEARCH_GRAPH_NEO4J_URI / _USER / _PASSWORD   없으면 NEO4J_LOCAL_URI / _USER / _PASSWORD
- SEARCH_GRAPH_NEO4J_DATABASE  기본 kgeval
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import logging
import os
import threading
import time
from typing import Protocol

logger = logging.getLogger(__name__)

DEFAULT_DATABASE = "kgeval"
DEFAULT_TIMEOUT_SECONDS = 2.0  # 쿼리 1회
DEFAULT_CONNECT_TIMEOUT_SECONDS = 5.0  # Windows의 localhost는 ::1을 먼저 시도해 약 2초가 걸리기도 한다
DEFAULT_COOLDOWN_SECONDS = 60.0

PAIR_QUERY = """
UNWIND $ids AS origin
MATCH (v:ViolationType)-[:DEFINED_BY]->(:LegalProvision {source_chunk_id: origin})
WHERE coalesce(v.status, 'active') = 'active'
WITH origin, collect(DISTINCT v) AS types
WHERE size(types) = 1
UNWIND types AS v
MATCH (v)-[:DEFINED_BY]->(p:LegalProvision)
WHERE p.source_chunk_id IS NOT NULL AND p.source_chunk_id <> origin
RETURN DISTINCT origin, v.code AS code, p.source_chunk_id AS chunk_id,
                v.name AS name, v.rule_version AS rule_version
ORDER BY origin, chunk_id
"""


# guarded_v11: 조항 간 인용(같은 문서 '제N조 각 호'). src.graph_loading.provision_references가 적재한다.
REFERENCE_QUERY = """
UNWIND $ids AS origin
MATCH (:LegalProvision {source_chunk_id: origin})-[r:REFERENCES]->(p:LegalProvision)
WHERE p.source_chunk_id IS NOT NULL AND p.source_chunk_id <> origin
RETURN DISTINCT origin, coalesce(r.citation, '') AS code, p.source_chunk_id AS chunk_id
ORDER BY origin, chunk_id
"""


@dataclass(frozen=True)
class GraphLink:
    """origin 청크와 같은 위반 유형(code)을 정의하는 짝 조항 청크."""
    origin_chunk_id: str
    chunk_id: str
    code: str
    name: str | None = None
    rule_version: str | None = None


class GraphExpander(Protocol):
    name: str

    def paired_provisions(self, chunk_ids: Sequence[str]) -> list[GraphLink]:
        """실패해도 예외 대신 빈 목록을 돌려준다."""


class Neo4jGraphExpander:
    name = "neo4j-defined-by-pair-v1"

    def __init__(self, uri: str, user: str, password: str, database: str = DEFAULT_DATABASE, *,
                 timeout: float = DEFAULT_TIMEOUT_SECONDS, connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
                 cooldown: float = DEFAULT_COOLDOWN_SECONDS,
                 driver_factory: Callable[[], object] | None = None, clock: Callable[[], float] = time.monotonic):
        self.database, self.timeout, self.cooldown = database, timeout, cooldown
        self._uri = uri
        self._factory = driver_factory or (lambda: self._connect(uri, user, password, connect_timeout))
        self._clock = clock
        self._driver = None
        self._paused_until = 0.0
        self._lock = threading.Lock()

    @staticmethod
    def _connect(uri, user, password, timeout):
        from neo4j import GraphDatabase  # 그래프를 쓰는 환경에서만 불러온다
        # liveness: 1분 넘게 쉰 연결은 쓰기 전에 확인한다. 워커가 계속 떠 있으면 쉬는 사이 서버가 연결을 끊을 수 있다
        return GraphDatabase.driver(uri, auth=(user, password), connection_timeout=timeout,
                                    connection_acquisition_timeout=timeout, liveness_check_timeout=60)

    def paired_provisions(self, chunk_ids: Sequence[str]) -> list[GraphLink]:
        return self._links(PAIR_QUERY, chunk_ids)

    def referenced_provisions(self, chunk_ids: Sequence[str]) -> list[GraphLink]:
        """origin 조항이 REFERENCES로 가리키는 조항. code에는 인용 표기(예: '제2조 각 호')가 들어간다."""
        return self._links(REFERENCE_QUERY, chunk_ids)

    def _links(self, query: str, chunk_ids: Sequence[str]) -> list[GraphLink]:
        ids = list(dict.fromkeys(cid for cid in chunk_ids if cid))
        if not ids:
            return []
        with self._lock:
            if self._clock() < self._paused_until:
                return []
            try:
                from neo4j import READ_ACCESS, Query
                if self._driver is None:
                    self._driver = self._factory()
                # 자동 커밋 쿼리: execute_query와 달리 재시도하지 않아 장애 시 한 번만 기다린다
                with self._driver.session(database=self.database, default_access_mode=READ_ACCESS) as session:
                    records = [record.data() for record in session.run(Query(query, timeout=self.timeout), ids=ids)]
            except Exception as exc:  # noqa: BLE001 - 그래프 장애는 검색을 막지 않는다
                self._paused_until = self._clock() + self.cooldown
                logger.warning("graph expansion skipped", extra={
                    "graph": self.name, "uri": self._uri, "database": self.database,
                    "error": f"{type(exc).__name__}: {exc}", "pause_seconds": self.cooldown})
                return []
        return [GraphLink(r["origin"], r["chunk_id"], r["code"], r.get("name"), r.get("rule_version")) for r in records]

    def close(self) -> None:
        with self._lock:
            if self._driver is not None:
                self._driver.close()
                self._driver = None


def pair_next_to_origin_enabled(env: Mapping[str, str] | None = None) -> bool:
    """SEARCH_PAIR_NEXT_TO_ORIGIN. 짝 조항을 출발 조항 바로 뒤에 놓는 선택 옵션. 설정하지 않으면 끈다(맨 뒤에 덧붙임)."""
    env = os.environ if env is None else env
    return (env.get("SEARCH_PAIR_NEXT_TO_ORIGIN") or "off").strip().lower() in {"on", "1", "true", "yes"}


def place_pairs_after_origins(items: Sequence, pairs: Sequence) -> list:
    """짝 조항(pairs)을 출발 조항 바로 뒤에 끼워 넣는다. 순서만 바꾸고 근거를 더하거나 빼지 않는다.

    출발 조항은 짝 조항의 첫 supportingSources다. items끼리의 순서와 같은 출발 조항을 둔 짝끼리의 순서는
    그대로다. 출발 조항이 items에 없는 짝은 기존처럼 맨 뒤에 남긴다.
    """
    known = {item.chunkId for item in items}
    by_origin, rest = {}, []
    for pair in pairs:
        origin = pair.supportingSources[0].chunkId if pair.supportingSources else None
        if origin in known:
            by_origin.setdefault(origin, []).append(pair)
        else:
            rest.append(pair)
    out = []
    for item in items:
        out.append(item)
        out.extend(by_origin.pop(item.chunkId, []))
    return out + rest


def graph_expander_from_env(env: Mapping[str, str] | None = None) -> GraphExpander | None:
    """환경 변수로 그래프 확장기를 만든다. 꺼져 있거나 접속 정보가 없으면 None."""
    env = os.environ if env is None else env
    if (env.get("SEARCH_GRAPH_EXPANSION") or "").strip().lower() in {"off", "0", "false", "no"}:
        return None
    uri = env.get("SEARCH_GRAPH_NEO4J_URI") or env.get("NEO4J_LOCAL_URI")
    user = env.get("SEARCH_GRAPH_NEO4J_USER") or env.get("NEO4J_LOCAL_USER")
    password = env.get("SEARCH_GRAPH_NEO4J_PASSWORD") or env.get("NEO4J_LOCAL_PASSWORD")
    if not (uri and user and password):
        logger.info("graph expansion disabled: Neo4j connection is not configured")
        return None
    return Neo4jGraphExpander(uri, user, password, env.get("SEARCH_GRAPH_NEO4J_DATABASE") or DEFAULT_DATABASE)
