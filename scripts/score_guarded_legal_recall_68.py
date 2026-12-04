"""운영 guarded_v8 검색 경로로 승인 입력 68건을 다시 검색하고 실험 러너와 같은 지표로 채점한다.

비교 기준은 2026-12-03 실험의 guard_r012_signal 기록이다. 라벨은 채점에만 쓴다.
판정 프롬프트 토큰 수는 재지 않는다(Qwen2.5 토크나이저가 있으면 verify_guarded_legal_recall.py 사용).
실행: uv run python -m scripts.score_guarded_legal_recall_68
"""
import json, sys
from datetime import date
from types import SimpleNamespace
sys.path.insert(0, '.')
from pathlib import Path
import scripts.experiment_legal_recall as E
from src.model.build_finetune_data import make_job
from src.retrieval.search_evidence import initialize_search
from src.retrieval.legal_recall_v8 import STRATEGY_VERSION
from src.supervisor.retrieval_evidence import retrieval_request
from src.supervisor.violation_codes import allowed_codes, load_annex1_codes

inputs = [Path('data/data_evaluation/model_train_candidates_v1.jsonl'), Path('tmp/annex1_recall/valtest_main.jsonl')]
rows = E.read_inputs(inputs, 68)
old = json.load(open('tmp/annex1_recall/experiment_68_clause_guard.json', encoding='utf-8'))
base = {r['id']: r for r in old['experiments']['guard_r012_signal']['records']}
svc = initialize_search(old['index_version'], retriever='fused', graph_expansion=False, legal_strategy='guarded_v8')
annex1 = load_annex1_codes()
code_for = lambda h: ([] if h.temporal_status in {"SCHEDULED", "EXPIRED"} else
                      allowed_codes(h.document_title, h.citation, h.chunk_id, annex1))
recs = []
for row in rows:
    resp = svc.search_evidence(retrieval_request(make_job(row), date.fromisoformat(row['asOfDate'])))
    assert resp.status not in {"FAILED", "PARTIAL"}, row['id']
    laws = [x for x in resp.results if x.evidenceType == 'LEGAL_PROVISION']
    hits = [SimpleNamespace(chunk_id=x.chunkId, document_title=x.documentTitle, citation=x.citation,
                            temporal_status=x.temporalStatus, text=x.quote) for x in laws]
    recs.append({'id': row['id'], **E.evaluate(hits, row, code_for)})
s = E.summarize(recs, base)
lost = [(r['id'], m[-4:]) for r in recs for m in r['gold_missing'] if m not in base[r['id']]['gold_missing']]
gain = [(r['id'], m[-4:]) for r in recs for m in base[r['id']]['gold_missing'] if m not in r['gold_missing']]
changed = [r['id'] for r in recs if r['law_ids'] != base[r['id']]['law_ids']]
out = {'strategy': STRATEGY_VERSION, 'index_version': old['index_version'],
       'input_sha256': old['input_sha256'], 'summary': {k: v for k, v in s.items() if 'token' not in k},
       'gold_rows_gained': gain, 'gold_rows_lost': lost, 'cases_with_changed_law_ids': changed, 'records': recs}
Path('tmp/annex1_recall/guarded_v8_1_operational_68.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps({k: v for k, v in out.items() if k != 'records'}, ensure_ascii=False, indent=1))
