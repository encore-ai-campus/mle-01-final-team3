"""Official VectorCypherRetriever with the existing policy-filtered candidate set.

Snapshot-specific labels keep different embedding releases separate. Metadata
pre-filtering happens BEFORE top_k; filtering a global ANN top_k afterwards can
lose all legal candidates. Original text always comes from the verified corpus.
"""
from dataclasses import replace
import hashlib
import json
import logging
import math
import os

from src.retrieval.bm25_retriever import make_hit, validate_k

logger = logging.getLogger(__name__)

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
    def __init__(self, dense, official, driver=None):
        self.original, self.official, self.driver = dense, official, driver
        self.expand_graph = True
        for attr in ("chunks", "titles", "statuses", "temporal_metadata", "embedder", "article_headings"):
            setattr(self, attr, getattr(dense, attr, None))
        self.meta = {**dense.meta, "retriever": "neo4j-vector-cypher"}
        self.by_id = {c["chunk_id"]: c for c in self.chunks}

    def scope_size(self, *args, **kwargs):
        return self.original.scope_size(*args, **kwargs)

    def search(self, query, k=10, scope="all", current_only=False, *, as_of_date=None,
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


def from_env(dense):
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
        return Neo4jCypherDense(dense, official, driver)
    except Exception:
        driver.close()
        raise
