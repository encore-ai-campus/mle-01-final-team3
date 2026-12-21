"""Read-only law review triage. Outputs are candidates, not legal determinations.

Usage: python -m scripts.audit_law_review_candidates --as-of 2026-12-17 --out-dir output/law_review_candidates
Frequency is document presence per case, separately for a named evaluation answer key
and one named search snapshot; it is not production or demonstration usage.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from src.data_chunking.chunk_store import TEXT_PATH
from src.retrieval.bm25_retriever import is_law_chunk
from src.retrieval.document_status import load_temporal_metadata, temporal_status

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / 'data/document_registry.csv'
GOLD = ROOT / 'data/data_evaluation/cp07_final/tasks/CP07_team_search_AI_VERIFIED/answer_key/search.jsonl'
SNAPSHOT = ROOT / 'data/data_evaluation/search_baseline/eval_ad78_validity_after_20261221/search_results.jsonl'
TARGET = '48310e25251a7f7a'


def normalize_title(title):
    return re.sub(r'[\sㆍ·･\-()（）★「」]', '', title or '')


def ids(value):
    if isinstance(value, str):
        yield from re.findall(r'(?<![a-f0-9])([a-f0-9]{16}):[A-Za-z0-9:_-]+', value)
    elif isinstance(value, (list, tuple)):
        for x in value:
            yield from ids(x)
    elif isinstance(value, dict):
        for x in value.values():
            yield from ids(x)


def usage(path, mode):
    if not path.exists():
        return None, 0
    counts, count = Counter(), 0
    with path.open(encoding='utf-8-sig') as fh:
        for line in fh:
            if not line.strip():
                continue
            row = json.loads(line)
            if mode == 'gold':
                ref = row.get('reference') or {}
                data = (ref.get('required_evidence_ids', []), ref.get('supporting_evidence_ids', []))
            else:
                data = [r.get('chunkId', '') for r in row.get('response', {}).get('results', [])
                        if r.get('evidenceType') == 'LEGAL_PROVISION']
            for doc in set(ids(data)):
                counts[doc] += 1
            count += 1
    return counts, count


def audit(as_of):
    with REGISTRY.open(encoding='utf-8-sig', newline='') as fh:
        registry = {r['document_id']: r for r in csv.DictReader(fh)}
    temporal = load_temporal_metadata()
    chunks = defaultdict(list)
    with TEXT_PATH.open(encoding='utf-8') as fh:
        for line in fh:
            c = json.loads(line)
            if is_law_chunk(c):
                chunks[c['document_id']].append(c)
    gold, gold_n = usage(GOLD, 'gold')
    results, result_n = usage(SNAPSHOT, 'snapshot')
    groups = defaultdict(list)
    for doc, items in chunks.items():
        row = registry.get(doc, {})
        groups[normalize_title(row.get('title'))].append(doc)
    multiples = {name: docs for name, docs in groups.items() if name and len(docs) > 1}
    documents, provisos = [], []
    for doc, items in chunks.items():
        row, meta = registry.get(doc, {}), temporal.get(doc, {})
        name = normalize_title(row.get('title'))
        unknown = sum(temporal_status({**meta, **{k: c[k] for k in ('effective_from', 'effective_to',
                      'validity_verified', 'temporal_conflict') if k in c}}, as_of) == 'UNKNOWN' for c in items)
        candidates = []
        for index, c in enumerate(items):
            text = c.get('text') or ''
            nearby = '\n'.join((x.get('text') or '')[-1000:] for x in items[max(0, index-2):index])
            context = nearby + '\n' + text
            clause = re.search(r'제\s*1\s*조\s*\(\s*시행일\s*\)|부\s*칙', context)
            effective = re.search(r'(부터|날|일)\s*(?:부터\s*)?시행(?:한다|한다\.|한다\s|하되|하며)', text)
            if '다만' in text and effective and (clause or c.get('chunk_type') == 'addendum'):
                candidate = {'document_id': doc, 'chunk_id': c['chunk_id'], 'text': text[:1500]}
                provisos.append(candidate)
                candidates.append(c['chunk_id'])
        documents.append({'document_id': doc, 'title': row.get('title', ''), 'version': row.get('version', ''),
            'source_path': row.get('source_path', ''), 'chunk_count': len(items),
            'document_temporal_status': temporal_status(meta, as_of), 'effective_from': meta.get('effective_from', ''),
            'effective_to': meta.get('effective_to', ''), 'validity_verified': meta.get('validity_verified', ''),
            'unknown_chunk_count': unknown, 'same_title_document_count': len(multiples.get(name, [])),
            'proviso_candidate_count': len(candidates), 'gold_case_count': gold[doc] if gold is not None else None,
            'snapshot_case_count': results[doc] if results is not None else None})
    documents.sort(key=lambda x: (-(x['gold_case_count'] or 0), -(x['snapshot_case_count'] or 0), x['title'], x['document_id']))
    target_row = registry.get(TARGET, {})
    source = ROOT / target_row.get('source_path', '')
    raw = json.loads(source.read_text(encoding='utf-8'))
    page_map = raw.get('document', {}).get('page_map', [])
    annexes = []
    for n in range(1, 7):
        part = re.compile(r'별표\s*' + str(n) + r'(?!\d)')
        pages = [p['page'] for p in page_map if part.search(p.get('part', ''))]
        direct = [c['chunk_id'] for c in chunks.get(TARGET, [])
                  if c['chunk_id'].startswith(f'{TARGET}:B{n:03d}') or c.get('source_page') in pages]
        pdf = ROOT / f'data/source_documents/2025-60/annex_{n}.pdf'
        annexes.append({'annex': n, 'mapped_pages': pages, 'direct_chunk_ids': direct,
                        'official_pdf_available': pdf.is_file(),
                        'pdf_sha256': hashlib.sha256(pdf.read_bytes()).hexdigest() if pdf.is_file() else None})
    return {'as_of': as_of, 'scope': '등록된 텍스트 청크가 있는 법령·고시; 정규화한 문서명은 검토 후보',
            'frequency_sources': {'gold': str(GOLD.relative_to(ROOT)), 'gold_cases': gold_n,
                                  'snapshot': str(SNAPSHOT.relative_to(ROOT)), 'snapshot_cases': result_n,
                                  'unit': '문서가 해당 케이스에 1회 이상 등장한 케이스 수; 운영·시연 빈도 아님'},
            'documents': documents, 'same_title_groups': multiples, 'proviso_candidates': provisos,
            'annex_2025_60': annexes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', default='2026-12-17')
    parser.add_argument('--out-dir', type=Path, default=ROOT / 'output/law_review_candidates')
    args = parser.parse_args()
    report = audit(args.as_of)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / 'audit.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    with (args.out_dir / 'documents.csv').open('w', encoding='utf-8-sig', newline='') as fh:
        writer = csv.DictWriter(fh, fieldnames=list(report['documents'][0]))
        writer.writeheader()
        writer.writerows(report['documents'])
    docs = {x['document_id']: x for x in report['documents']}
    lines = [f"# 법령 검토 후보 ({args.as_of})", '', report['scope'], '',
             '빈도는 정답셋 또는 지정 검색 실행의 케이스 수이며 운영·시연 실제 빈도가 아니다.',
             f"정답셋 {report['frequency_sources']['gold_cases']}건: {report['frequency_sources']['gold']}",
             f"검색 스냅샷 {report['frequency_sources']['snapshot_cases']}건: {report['frequency_sources']['snapshot']}", '',
             '## 같은 이름의 문서가 여러 건인 그룹', '']
    for title, group in sorted(report['same_title_groups'].items()):
        lines.append(f'- {title}')
        for doc in group:
            d = docs[doc]
            lines.append(f"  - {doc} | {d['version'] or '판 미상'} | {d['document_temporal_status']} | {d['effective_from'] or '?'} ~ {d['effective_to'] or '?'} | {d['source_path']}")
    lines.extend(['', '## 사용 빈도 상위 문서', '', '| 문서 | ID | 정답셋 케이스 | 검색 결과 케이스 | UNKNOWN 청크 |', '|---|---|---:|---:|---:|'])
    for d in report['documents'][:20]:
        lines.append(f"| {d['title']} | {d['document_id']} | {d['gold_case_count']} | {d['snapshot_case_count']} | {d['unknown_chunk_count']} |")
    lines.extend(['', '## UNKNOWN 문서', ''])
    for d in report['documents']:
        if d['unknown_chunk_count']:
            lines.append(f"- {d['title']} ({d['document_id']}, {d['version'] or '판 미상'}): {d['unknown_chunk_count']}/{d['chunk_count']} 청크, 문서 상태 {d['document_temporal_status']}, 시행일 {d['effective_from'] or '미상'}")
    lines.extend(['', '## 부칙 시행 단서 후보', '', '자동 탐지 결과로, 적용 범위와 시행일은 원문 검수가 필요하다.', ''])
    for c in report['proviso_candidates']:
        lines.append(f"- {docs[c['document_id']]['title']} `{c['chunk_id']}`: {re.sub(r'\s+', ' ', c['text'])[:350]}")
    lines.extend(['', '## 제2025-60호 별표', '', '페이지 매핑과 별표 청크 ID를 대조한 결과이며, 단순 인용 문구는 포함으로 세지 않는다.', ''])
    for a in report['annex_2025_60']:
        lines.append(f"- 별표 {a['annex']}: 직접 매핑 청크 {len(a['direct_chunk_ids'])}건, 공식 PDF {'있음' if a['official_pdf_available'] else '없음'}")
    (args.out_dir / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps({'documents': len(report['documents']), 'groups': len(report['same_title_groups']),
          'unknown_documents': sum(d['unknown_chunk_count'] > 0 for d in report['documents']),
          'proviso_candidates': len(report['proviso_candidates']), 'annexes': report['annex_2025_60'],
          'output': str(args.out_dir)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
