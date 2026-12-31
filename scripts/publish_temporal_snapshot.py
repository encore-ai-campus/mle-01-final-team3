"""Clone a verified pgvector/Neo4j snapshot with updated status metadata.

예전 file-v0 색인 전용이다. body-v1 색인(청킹 규칙 합의서 13절)은 날짜가 바뀌어도 그대로 쓰므로 필요 없다.

Dry run by default. --apply creates a new version without deleting old data.
The source corpus, registry, selection and vector fingerprints must match.
"""
import argparse
import copy
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
from psycopg2.extras import Json
from dotenv import load_dotenv
from neo4j import GraphDatabase

from src.data_chunking.chunk_store import ROOT, TEXT_PATH
from src.retrieval import dense_index as D
from src.retrieval.bm25_retriever import file_sha256
from src.retrieval.corpus import load_index_chunks
from src.retrieval.document_status import REGISTRY_PATH, STATUS_PATH, load_temporal_metadata
from src.retrieval.neo4j_cypher_retriever import connection_config, snapshot_fingerprint, snapshot_names
from src.retrieval.vector_backend import agent_database_url


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source-version', required=True)
    p.add_argument('--apply', action='store_true')
    args = p.parse_args()
    load_dotenv(ROOT / '.env')
    url = agent_database_url()
    connection = psycopg2.connect(url)
    driver = None
    try:
        with connection.cursor() as cur:
            cur.execute('SELECT manifest FROM dense_index_versions WHERE index_version=%s', (args.source_version,))
            r = cur.fetchone()
            if not r:
                raise ValueError('source pgvector snapshot missing')
            old = r[0] if isinstance(r[0], dict) else json.loads(r[0])
            if D._identity(old) == D.IDENTITY_BODY:
                raise ValueError('body-v1 색인은 날짜 파일을 불러올 때마다 읽으므로 새 판을 복제할 필요가 없다')
            cur.execute('SELECT chunk_id FROM chunk_embeddings WHERE index_version=%s', (args.source_version,))
            pg_ids = [x[0] for x in cur.fetchall()]
        chunks = load_index_chunks(TEXT_PATH)
        ids = [c['chunk_id'] for c in chunks]
        if (old['index_version'] != args.source_version or old['corpus']['sha256'] != file_sha256(TEXT_PATH)
                or old['metadata']['registry_sha256'] != file_sha256(REGISTRY_PATH)
                or len(ids) != len(pg_ids) or set(ids) != set(pg_ids)
                or old['selection_sha256'] != D._digest(ids) or old['corpus']['chunk_count'] != len(ids)):
            raise ValueError('source corpus, registry or stored IDs differ; cannot reuse vectors')
        load_temporal_metadata(STATUS_PATH)
        metadata = {'registry_sha256': file_sha256(REGISTRY_PATH), 'status_sha256': file_sha256(STATUS_PATH)}
        version = D._version(old['model'], old['corpus']['sha256'], metadata, ids, False, old['index_text_format'])
        if version == args.source_version:
            raise ValueError('metadata produces the source version; nothing to publish')
        manifest = copy.deepcopy(old)
        manifest['metadata'], manifest['index_version'] = metadata, version
        manifest['build'] = {**manifest['build'], 'finished_at': datetime.now(timezone.utc).isoformat(),
                             'reuse': {'from_index_version': args.source_version,
                                       'reused_chunk_count': len(ids), 'rule': 'identical corpus and registry; metadata only'}}
        old_label, _ = snapshot_names(args.source_version)
        new_label, new_index = snapshot_names(version)
        uri, user, password, db = connection_config()
        driver = GraphDatabase.driver(uri, auth=(user, password))
        s = driver.execute_query('MATCH (s:RetrievalSnapshot {version:$v}) RETURN s.ready AS ready, s.fingerprint AS fingerprint',
                                 v=args.source_version, database_=db).records
        if len(s) != 1 or not s[0]['ready'] or s[0]['fingerprint'] != snapshot_fingerprint(old):
            raise ValueError('source Neo4j snapshot is not ready or fingerprint differs')
        neo = driver.execute_query(f'MATCH (n:`{old_label}`) RETURN n.chunk_id AS id', database_=db).records
        if len(neo) != len(ids) or {r['id'] for r in neo} != set(ids):
            raise ValueError('source Neo4j chunk IDs differ')
        out = ROOT / 'output/temporal_snapshot'
        out.mkdir(parents=True, exist_ok=True)
        (out / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        print(json.dumps({'source': args.source_version, 'version': version, 'count': len(ids),
                          'neo4j_database': db, 'apply': args.apply}, ensure_ascii=False), flush=True)
        if not args.apply:
            return
        existing = driver.execute_query('MATCH (s:RetrievalSnapshot {version:$v}) RETURN s.fingerprint AS fp, s.ready AS ready',
                                        v=version, database_=db).records
        if existing and existing[0]['fp'] != snapshot_fingerprint(manifest):
            raise ValueError('refusing to overwrite mismatched Neo4j snapshot')
        if not existing or not existing[0]['ready']:
            driver.execute_query('MERGE (s:RetrievalSnapshot {version:$v}) ON CREATE SET s.fingerprint=$fp, s.ready=false',
                                 v=version, fp=snapshot_fingerprint(manifest), database_=db)
            driver.execute_query(f'CREATE CONSTRAINT `{new_index}_id` IF NOT EXISTS FOR (n:`{new_label}`) REQUIRE n.chunk_id IS UNIQUE', database_=db)
            for start in range(0, len(ids), 500):
                batch = ids[start:start+500]
                q = f'''UNWIND $ids AS id MATCH (old:`{old_label}` {{chunk_id:id}})
                MERGE (n:`{new_label}` {{chunk_id:id}})
                ON CREATE SET n.embedding=old.embedding, n.index_version=$version RETURN count(n) AS n'''
                count = driver.execute_query(q, ids=batch, version=version, database_=db).records[0]['n']
                if count != len(batch):
                    raise RuntimeError('Neo4j clone batch incomplete')
                if start % 5000 == 0: print(f'Neo4j {start+len(batch)}/{len(ids)}', flush=True)
            driver.execute_query(f"CREATE VECTOR INDEX `{new_index}` IF NOT EXISTS FOR (n:`{new_label}`) ON n.embedding OPTIONS {{indexConfig: {{`vector.dimensions`: {int(old['model']['dim'])}, `vector.similarity_function`: 'cosine'}}}}", database_=db)
            driver.execute_query('CALL db.awaitIndex($name, 300)', name=new_index, database_=db)
            n = driver.execute_query(f'MATCH (n:`{new_label}`) RETURN count(n) AS n', database_=db).records[0]['n']
            mismatch = driver.execute_query(f'''MATCH (n:`{new_label}`)
                OPTIONAL MATCH (old:`{old_label}` {{chunk_id:n.chunk_id}})
                WITH n, old
                WHERE old IS NULL OR n.embedding IS NULL OR n.embedding <> old.embedding OR n.index_version <> $version
                RETURN count(*) AS n''', version=version, database_=db).records[0]['n']
            if n != len(ids) or mismatch: raise RuntimeError('Neo4j target vectors or count mismatch')
            driver.execute_query('MATCH (s:RetrievalSnapshot {version:$v}) SET s.ready=true', v=version, database_=db)
        with connection, connection.cursor() as cur:
            cur.execute('SELECT manifest FROM dense_index_versions WHERE index_version=%s', (version,))
            prior = cur.fetchone()
            if prior:
                existing_manifest = prior[0] if isinstance(prior[0], dict) else json.loads(prior[0])
                if snapshot_fingerprint(existing_manifest) != snapshot_fingerprint(manifest):
                    raise ValueError('refusing to overwrite mismatched pgvector snapshot')
            else:
                cur.execute('INSERT INTO dense_index_versions (index_version, manifest) VALUES (%s,%s)', (version, Json(manifest)))
                cur.execute('INSERT INTO chunk_embeddings (index_version, chunk_id, embedding) SELECT %s, chunk_id, embedding FROM chunk_embeddings WHERE index_version=%s', (version,args.source_version))
            cur.execute('SELECT count(*) FROM chunk_embeddings WHERE index_version=%s', (version,))
            if cur.fetchone()[0] != len(ids): raise RuntimeError('pgvector target count mismatch')
            cur.execute('''SELECT count(*) FROM chunk_embeddings n LEFT JOIN chunk_embeddings o
                ON o.index_version=%s AND o.chunk_id=n.chunk_id
                WHERE n.index_version=%s AND (o.chunk_id IS NULL OR n.embedding <> o.embedding)''',
                (args.source_version, version))
            if cur.fetchone()[0]: raise RuntimeError('pgvector target vectors differ')
        print(json.dumps({'published': version, 'count': len(ids)}, ensure_ascii=False), flush=True)
    finally:
        if driver: driver.close()
        connection.close()


if __name__ == '__main__':
    main()
