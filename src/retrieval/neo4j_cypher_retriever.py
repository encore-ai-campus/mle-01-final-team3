"""Official VectorCypherRetriever with the existing policy-filtered candidate set.

Snapshot-specific labels keep different embedding releases separate. Metadata
pre-filtering happens BEFORE top_k; filtering a global ANN top_k afterwards can
lose all legal candidates. Original text always comes from the verified corpus.

Neo4j 장애 대체 (SEARCH_NEO4J_FALLBACK, 기본 on, 2026-12-20 결정)
- 시작할 때 Neo4j에 연결하지 못하거나 검색 벡터 스냅숏이 없으면, 검색기는 만들되 기존 dense(pgvector)로 찾는다.
  잠시(FALLBACK_COOLDOWN_SECONDS) 뒤 다시 연결해 본다. 스냅숏 불일치처럼 데이터 문제면 다시 시도해도 대체가 계속된다.
- 검색 중 Neo4j 호출이 실패하면 그 요청은 기존 dense로 찾고, 잠시 Neo4j를 부르지 않는다.
- 대체한 결과에는 retrieval_methods에 FALLBACK_METHOD를 남기고 경고 로그를 쓴다 (조용히 대체하지 않는다).
  그래프 짝 조항은 기존 fused와 같이 그래프 확장기가 붙인다.
- 근거: 2026-12-20 광고 78건 재측정에서 fused와 neo4j_fused 결과가 78/78 순서까지 같았다
  (docs/experiments/neo4j_fused_광고78건_재측정_2026-12-20.md). 끄면(off) 예전처럼 Neo4j 실패가 검색 실패다.
"""
from dataclasses import replace
import hashlib
import json
import logging
import math
import os
import time

from src.retrieval.bm25_retriever import make_hit, validate_k

logger = logging.getLogger(__name__)
FALLBACK_COOLDOWN_SECONDS = 60.0
FALLBACK_METHOD = "dense-fallback"  # Neo4j 대신 기존 dense로 찾았다는 표시 (근거 경로의 검색 방식에 보인다)


def fallback_enabled(env=None) -> bool:
    """SEARCH_NEO4J_FALLBACK (on 기본 | off)."""
    env = os.environ if env is None else env
    return (env.get("SEARCH_NEO4J_FALLBACK") or "on").strip().lower() != "off"

RETRIEVAL_QUERY = """WITH node, score,
     collect { MATCH (v:ViolationType)-[:DEFINED_BY]->
                       (:LegalProvision {source_chunk_id: node.chunk_id})
               WHERE $expand_graph AND coalesce(v.status, 'active') = 'active'
               RETURN DISTINCT v } AS types
RETURN node.chunk_id AS chunk_id, score,
       collect { UNWIND CASE WHEN size(types) = 1 THEN types ELSE [] END AS v
                 MATCH (v)-[:DEFINED_BY]->(p:LegalProvision)
                 WHERE p.source_chunk_id IS NOT NULL AND p.source_chunk_id <> node.chunk_id
                 RETURN DISTINCT {chunk_id: p.source_chunk_id, code: v.code, name: v.name,
                                  rule_version: v.rule_version} AS pair } AS pairs
"""


def snapshot_names(version):
    suffix = hashlib.sha256(version.encode()).hexdigest()[:24]
    return f"Retrieval_{suffix}", f"retrieval_vector_{suffix}"


def snapshot_fingerprint(meta):
    fields = {k: meta[k] for k in ("index_version", "model", "corpus", "metadata",
              "selection_sha256", "embeddings_sha256", "chunk_ids_sha256", "index_text_format")}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def connection_config(env=None):
    env = os.environ if env is None else env
    uri = env.get("SEARCH_GRAPH_NEO4J_URI") or env.get("NEO4J_LOCAL_URI")
    user = env.get("SEARCH_GRAPH_NEO4J_USER") or env.get("NEO4J_LOCAL_USER") or "neo4j"
    password = env.get("SEARCH_GRAPH_NEO4J_PASSWORD") or env.get("NEO4J_LOCAL_PASSWORD")
    database = env.get("SEARCH_GRAPH_NEO4J_DATABASE") or "kgeval"
    if not uri or not password:
        raise ValueError("neo4j_fused requires SEARCH_GRAPH_NEO4J_* or NEO4J_LOCAL_* credentials")
    return uri, user, password, database


class Neo4jCypherDense:
    """official=None이면 아직 Neo4j에 연결하지 못한 상태다 (fallback=True일 때만). connect로 다시 연결해 본다."""

    def __init__(self, dense, official, driver=None, *, fallback=False, connect=None,
                 cooldown=FALLBACK_COOLDOWN_SECONDS, clock=None):
        self.original, self.official, self.driver = dense, official, driver
        self.fallback, self._connect, self.cooldown = fallback, connect, cooldown
        self._clock = clock or (lambda: time.monotonic())
        self._paused_until = 0.0 if official is not None else self._clock() + cooldown
        self.fallback_count = 0
        self.expand_graph = True
        for attr in ("chunks", "titles", "statuses", "temporal_metadata", "embedder", "article_headings"):
            setattr(self, attr, getattr(dense, attr, None))
        self.meta = {**dense.meta, "retriever": "neo4j-vector-cypher"}
        self.by_id = {c["chunk_id"]: c for c in self.chunks}

    def scope_size(self, *args, **kwargs):
        return self.original.scope_size(*args, **kwargs)

    def search(self, query, k=10, scope="all", current_only=False, *, as_of_date=None,
               date_policy=None, filters=None, allowed_chunk_ids=None):
        kw = dict(as_of_date=as_of_date, date_policy=date_policy, filters=filters, allowed_chunk_ids=allowed_chunk_ids)
        if not self.fallback:
            return self._search_neo4j(query, k, scope, current_only, **kw)
        if self._clock() < self._paused_until or not self._ensure_connected():
            return self._search_fallback(query, k, scope, current_only, reason="Neo4j 쉬는 중", **kw)
        try:
            return self._search_neo4j(query, k, scope, current_only, **kw)
        except Exception as exc:  # noqa: BLE001 - Neo4j 장애는 기존 dense 검색으로 대체한다
            self._paused_until = self._clock() + self.cooldown
            return self._search_fallback(query, k, scope, current_only, reason=f"{type(exc).__name__}: {exc}", **kw)

    def _ensure_connected(self) -> bool:
        if self.official is not None:
            return True
        if self._connect is None:
            return False
        try:
            self.official, self.driver = self._connect()
        except Exception as exc:  # noqa: BLE001 - 아직 연결할 수 없다. 잠시 뒤 다시 시도한다
            self._paused_until = self._clock() + self.cooldown
            logger.warning("Neo4j 검색 벡터에 다시 연결하지 못했습니다. %.0f초 동안 기존 검색으로 찾습니다: %s: %s",
                           self.cooldown, type(exc).__name__, exc)
            return False
        logger.warning("Neo4j 검색 벡터에 다시 연결했습니다. 공식 VectorCypherRetriever로 돌아갑니다.")
        return True

    def _search_fallback(self, query, k, scope, current_only, *, reason, **kw):
        self.fallback_count += 1
        logger.warning("Neo4j 벡터 검색 대신 기존 dense 검색으로 찾습니다 (대체 %d회째, 이유: %s)",
                       self.fallback_count, reason)
        hits = self.original.search(query, k, scope, current_only, **kw)
        return [replace(h, retrieval_methods=tuple(dict.fromkeys((*h.retrieval_methods, FALLBACK_METHOD))))
                for h in hits]

    def _search_neo4j(self, query, k=10, scope="all", current_only=False, *, as_of_date=None,
                      date_policy=None, filters=None, allowed_chunk_ids=None):
        validate_k(k)
        candidates = self.original._candidates(scope, current_only, as_of_date=as_of_date,
                                               date_policy=date_policy, filters=filters)
        ids = [self.chunks[i]["chunk_id"] for i in candidates
               if allowed_chunk_ids is None or self.chunks[i]["chunk_id"] in allowed_chunk_ids]
        if not query.strip() or not ids:
            return []
        raw = self.official.get_search_results(query_vector=self.original._query_vector(query).tolist(),
            top_k=min(k, len(ids)), query_params={"expand_graph": self.expand_graph},
            filters={"chunk_id": {"$in": ids},
                                           "index_version": self.meta["index_version"]})
        permitted, seen, records = set(ids), set(), []
        for record in raw.records:
            cid, score = record["chunk_id"], float(record["score"])
            if cid not in permitted or cid in seen or not math.isfinite(score):
                raise ValueError("Neo4j returned a duplicate, invalid or out-of-candidate result")
            seen.add(cid)
            records.append((cid, score, record["pairs"]))
        records.sort(key=lambda row: (-row[1], row[0]))
        logger.info("VectorCypherRetriever search", extra={"index_version": self.meta["index_version"],
                    "eligible": len(ids), "returned": len(records)})
        return [replace(make_hit(self.by_id[cid], rank, score, self.titles, self.statuses,
                                 self.temporal_metadata, as_of_date),
                        graph_pairs=tuple(sorted({(p["chunk_id"], p["code"]) for p in pairs if p.get("code")})) if self.expand_graph else (),
                        graph_pair_details=tuple((p["chunk_id"],p["code"],p.get("name"),p.get("rule_version"))
                                                 for p in pairs if p.get("code")) if self.expand_graph else (),
                        retrieval_methods=("neo4j-vector-cypher",))
                for rank, (cid, score, pairs) in enumerate(records[:k], 1)]


def ensure_filter_metadata(official):
    """1.18.0 fetches _embedding_node_property but VectorCypher reads its alias.

    Keep this local to the adapter; do not modify installed package files.
    No-op when the upstream constructor already initializes the expected name.
    """
    if getattr(official, "_node_embedding_property", None) is None:
        official._node_embedding_property = official._embedding_node_property


def _connect(dense):
    """Neo4j에 연결하고 이 색인의 검색 스냅숏을 확인한다. (official, driver). 실패하면 예외."""
    from neo4j import GraphDatabase
    from neo4j_graphrag.retrievers import VectorCypherRetriever
    uri, user, password, database = connection_config()
    driver = GraphDatabase.driver(uri, auth=(user, password), connection_timeout=5,
                                 connection_acquisition_timeout=5)
    try:
        records = driver.execute_query("MATCH (s:RetrievalSnapshot {version: $version}) "
            "RETURN s.fingerprint AS fingerprint, s.ready AS ready", version=dense.meta["index_version"],
            database_=database).records
        if len(records) != 1 or not records[0]["ready"] or records[0]["fingerprint"] != snapshot_fingerprint(dense.meta):
            raise ValueError("Neo4j retrieval snapshot missing or mismatched; run load_neo4j_retrieval_index")
        label, index = snapshot_names(dense.meta["index_version"])
        count = driver.execute_query(f"MATCH (n:`{label}`) RETURN count(n) AS count", database_=database).records[0]["count"]
        if count != len(dense.chunks):
            raise ValueError("Neo4j retrieval snapshot count mismatch")
        official = VectorCypherRetriever(driver, index_name=index, retrieval_query=RETRIEVAL_QUERY,
                                         neo4j_database=database)
        ensure_filter_metadata(official)
        return official, driver
    except Exception:
        driver.close()
        raise


def from_env(dense, fallback=None):
    """neo4j_fused의 벡터 검색기. fallback(기본: SEARCH_NEO4J_FALLBACK, on)이면 Neo4j 장애 때 기존 dense로 찾는다.

    fallback이 꺼져 있으면 예전처럼 연결·스냅숏 문제를 바로 예외로 알린다 (검색기 준비 실패).
    """
    fallback = fallback_enabled() if fallback is None else fallback
    if not fallback:
        official, driver = _connect(dense)
        return Neo4jCypherDense(dense, official, driver)
    try:
        official, driver = _connect(dense)
    except Exception as exc:  # noqa: BLE001 - 시작 점검 실패: 기존 dense로 시작하고 잠시 뒤 다시 연결해 본다
        logger.warning("Neo4j 검색 벡터를 쓸 수 없어 기존 검색(dense+BM25)으로 시작합니다. "
                       "%.0f초마다 다시 연결해 봅니다: %s: %s", FALLBACK_COOLDOWN_SECONDS, type(exc).__name__, exc)
        return Neo4jCypherDense(dense, None, None, fallback=True, connect=lambda: _connect(dense))
    return Neo4jCypherDense(dense, official, driver, fallback=True, connect=lambda: _connect(dense))
