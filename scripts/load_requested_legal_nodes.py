"""Load the five requested legal source chunks into the existing graph schema.

Dry run by default. --apply writes only missing nodes and relationships, in one
transaction. Existing conflicting source text aborts instead of overwriting.
The source corpus and vector snapshots are not modified.
"""
import argparse
import csv
import hashlib
import json
import re
from pathlib import Path

from src.data_chunking.chunk_store import ROOT, TEXT_PATH
from src.graph_loading.extraction_loader import connect
from src.retrieval.document_status import load_temporal_metadata

IDS = (
    '48310e25251a7f7a:PG001:S0115',
    '48310e25251a7f7a:PG023:S0251',
    'f37acf14bfbd422a:B006:R005',
    '5840bab5b8cfa0a8:PG023:S0134',
    '5840bab5b8cfa0a8:PG006:S0037',
)
SOURCE = 'requested_legal_nodes_v1'


def rows():
    with (ROOT / 'data/document_registry.csv').open(encoding='utf-8-sig', newline='') as fh:
        registry = {r['document_id']: r for r in csv.DictReader(fh)}
    metadata = load_temporal_metadata()
    found = {}
    from src.retrieval import chunk_validity  # 청크 날짜는 날짜 파일이 기준이다(청킹 규칙 합의서 13절)
    dates = chunk_validity.dates_path_for(TEXT_PATH)
    overrides = chunk_validity.load(dates) if dates else {}
    with TEXT_PATH.open(encoding='utf-8') as fh:
        for line in fh:
            c = json.loads(line)
            if c.get('chunk_id') in IDS:
                if c['chunk_id'] in found:
                    raise ValueError('duplicate chunk ID')
                found[c['chunk_id']] = chunk_validity.merge_dates(c, overrides)
    if set(found) != set(IDS):
        raise ValueError(f'missing chunks: {sorted(set(IDS)-set(found))}')
    result = []
    for cid in IDS:
        c = found[cid]
        reg, temporal = registry[c['document_id']], dict(metadata[c['document_id']])
        temporal.update({k: c[k] for k in ('effective_from', 'effective_to', 'validity_verified', 'temporal_conflict') if k in c})
        if not c.get('text') or c.get('temporal_conflict'):
            raise ValueError(f'empty or conflicting chunk: {cid}')
        fake_page = c['document_id'] == '48310e25251a7f7a'
        result.append({'id': cid, 'doc': c['document_id'], 'title': reg['title'], 'version': reg['version'],
            'path': reg['source_path'], 'type': c['chunk_type'], 'text': c['text'],
            'sha256': hashlib.sha256(c['text'].encode()).hexdigest(),
            'span': (re.sub(r'^page\s+\d+', f"자료 순번 {c.get('source_page')} (원문 쪽 아님)", c.get('source_span') or '')
                     if fake_page else c.get('source_span')), 'page': None if fake_page else c.get('source_page'),
            'sequence': c.get('source_page') if fake_page else None,
            'start': temporal.get('effective_from') or None, 'end': temporal.get('effective_to') or None,
            'verified': temporal.get('validity_verified') in (True, 'true', 'True', '1')})
    return result


def preflight(tx, data):
    q = '''UNWIND $rows AS row
    OPTIONAL MATCH (c:Chunk {chunk_id: row.id})
    OPTIONAL MATCH (p:LegalProvision {provision_id: row.id})
    RETURN row.id AS id, c IS NOT NULL AS chunk_exists, p IS NOT NULL AS provision_exists,
           c.text AS chunk_text, p.text AS provision_text,
           c.document_id AS chunk_document, p.source_chunk_id AS provision_source'''
    out = [dict(r) for r in tx.run(q, rows=data)]
    by_id = {r['id']: r for r in out}
    if len(out) != len(data) or set(by_id) != {r['id'] for r in data}:
        raise ValueError('duplicate or missing graph keys')
    for row in data:
        old = by_id[row['id']]
        if old['chunk_document'] not in (None, row['doc']) or old['provision_source'] not in (None, row['id']):
            raise ValueError(f'conflicting graph source for {row["id"]}')
        for key in ('chunk_text', 'provision_text'):
            if old[key] is not None and old[key] != row['text']:
                raise ValueError(f'conflicting {key} for {row["id"]}')
    return [{k: v for k, v in x.items() if not k.endswith('_text')} for x in out]


def write(tx, data):
    preflight(tx, data)
    query = '''UNWIND $rows AS row
    MERGE (d:Document {document_id:row.doc})
      ON CREATE SET d.title=row.title, d.version=row.version, d.source_path=row.path, d.load_source=$source
    MERGE (ld:LegalDocument {source_id:row.doc})
      ON CREATE SET ld.name=row.title, ld.title=row.title, ld.source_document_id=row.doc,
                    ld.source_path=row.path, ld.load_source=$source
    MERGE (c:Chunk {chunk_id:row.id})
      ON CREATE SET c.document_id=row.doc, c.chunk_type=row.type, c.text=row.text,
                    c.source_path=row.path, c.source_span=row.span, c.source_page=row.page,
                    c.source_sequence=row.sequence, c.source_chunk_id=row.id, c.load_source=$source
    MERGE (d)-[:HAS_CHUNK]->(c)
    MERGE (p:LegalProvision {provision_id:row.id})
      ON CREATE SET p.document_id=row.doc, p.source_document_id=row.doc, p.source_chunk_id=row.id,
                    p.law_name=row.title, p.text=row.text, p.full_text=row.text,
                    p.label='원문 청크 단위 근거', p.provision_granularity='source_chunk',
                    p.effective_from=row.start, p.effective_to=row.end,
                    p.validity_verified=row.verified, p.load_source=$source
    MERGE (p)-[:PART_OF]->(ld)
    RETURN count(*) AS processed'''
    return tx.run(query, rows=data, source=SOURCE).single()['processed']


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--target', choices=['local', 'aura'], default='aura')
    p.add_argument('--apply', action='store_true')
    args = p.parse_args()
    data = rows()
    driver, db = connect(args.target)
    try:
        with driver.session(database=db) as session:
            plan = session.execute_read(preflight, data)
            result = {'target': args.target, 'database': db, 'plan': plan,
                      'chunks': [{k: v for k, v in row.items() if k != 'text'} for row in data]}
            if args.apply:
                result['processed'] = session.execute_write(write, data)
            print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        driver.close()


if __name__ == '__main__':
    main()
