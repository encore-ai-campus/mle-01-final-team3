"""Publish a verified local dense snapshot to separate Neo4j retrieval nodes.

Does not edit domain graph nodes or delete other releases. Re-runnable after
interruption; the ready marker is written only after vector index readiness.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.retrieval.bm25_retriever import file_sha256
from src.retrieval.dense_index import _digest, _validate_vectors
from src.retrieval.neo4j_cypher_retriever import connection_config, snapshot_fingerprint, snapshot_names


def read_snapshot(directory):
    directory = Path(directory)
    meta = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    ids = json.loads((directory / "chunk_ids.json").read_text(encoding="utf-8"))
    for filename, key in (("embeddings.npy", "embeddings_sha256"), ("chunk_ids.json", "chunk_ids_sha256"),
                          ("document_registry.csv", "registry_sha256"), ("document_status.csv", "status_sha256")):
        expected = meta["metadata"][key] if key in meta["metadata"] else meta[key]
        if file_sha256(directory / filename) != expected:
            raise ValueError(f"snapshot hash mismatch: {filename}")
    if len(ids) != len(set(ids)) or len(ids) != meta["corpus"]["chunk_count"]:
        raise ValueError("invalid chunk IDs")
    if meta["index_version"] != directory.name or _digest(ids) != meta["selection_sha256"]:
        raise ValueError("snapshot identity mismatch")
    vectors = np.load(directory / "embeddings.npy", allow_pickle=False)
    _validate_vectors(vectors, len(ids), meta["model"]["dim"])
    return meta, ids, vectors


def publish(driver, database, meta, ids, vectors, batch_size=500):
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    label, index = snapshot_names(meta["index_version"])
    version, fingerprint = meta["index_version"], snapshot_fingerprint(meta)
    def run(query, **params):
        return driver.execute_query(query, database_=database, **params).records
    run("CREATE CONSTRAINT retrieval_snapshot_version IF NOT EXISTS FOR (s:RetrievalSnapshot) REQUIRE s.version IS UNIQUE")
    existing = run("MATCH (s:RetrievalSnapshot {version: $version}) RETURN s.fingerprint AS fingerprint, s.ready AS ready", version=version)
    if existing and existing[0]["fingerprint"] != fingerprint:
        raise ValueError("refusing to overwrite another snapshot with the same version")
    if existing and existing[0]["ready"]:
        count = run(f"MATCH (n:`{label}`) RETURN count(n) AS count")[0]["count"]
        if count != len(ids):
            raise ValueError("published snapshot count mismatch")
        return {"version": version, "count": count, "index": index, "reused": True}
    run("MERGE (s:RetrievalSnapshot {version: $version}) SET s.fingerprint=$fingerprint, s.ready=false",
        version=version, fingerprint=fingerprint)
    run(f"CREATE CONSTRAINT `{index}_id` IF NOT EXISTS FOR (n:`{label}`) REQUIRE n.chunk_id IS UNIQUE")
    for start in range(0, len(ids), batch_size):
        rows = [{"chunk_id": cid, "embedding": vector.tolist()} for cid, vector in
                zip(ids[start:start+batch_size], vectors[start:start+batch_size])]
        run(f"UNWIND $rows AS row MERGE (n:`{label}` {{chunk_id: row.chunk_id}}) "
            "SET n.embedding=row.embedding, n.index_version=$version", rows=rows, version=version)
    dim = int(meta["model"]["dim"])
    run(f"CREATE VECTOR INDEX `{index}` IF NOT EXISTS FOR (n:`{label}`) ON n.embedding "
        f"OPTIONS {{indexConfig: {{`vector.dimensions`: {dim}, `vector.similarity_function`: 'cosine'}}}}")
    run("CALL db.awaitIndex($name, 300)", name=index)
    count = run(f"MATCH (n:`{label}`) RETURN count(n) AS count")[0]["count"]
    if count != len(ids):
        raise ValueError("snapshot count mismatch")
    run("MATCH (s:RetrievalSnapshot {version:$version}) SET s.ready=true", version=version)
    return {"version": version, "count": count, "index": index, "reused": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index-dir", required=True, type=Path)
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--database", help="explicit local/isolated target recommended")
    parser.add_argument("--local", action="store_true", help="use only NEO4J_LOCAL_* (ignore SEARCH_GRAPH endpoint)")
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args()
    meta, ids, vectors = read_snapshot(args.index_dir)
    load_dotenv(args.env_file)
    if args.local:
        for suffix in ("URI", "USER", "PASSWORD"):
            value = os.environ.get("NEO4J_LOCAL_" + suffix)
            if not value:
                raise ValueError("missing local Neo4j configuration: " + suffix)
            os.environ["SEARCH_GRAPH_NEO4J_" + suffix] = value
    from neo4j import GraphDatabase
    uri, user, password, database = connection_config()
    with GraphDatabase.driver(uri, auth=(user, password)) as driver:
        print(json.dumps(publish(driver, args.database or database, meta, ids, vectors, args.batch_size)))


if __name__ == "__main__":
    main()
