"""v5.7: 법무 보고서에 고정된 실행의 기록을 PDF에 보존한다."""
from io import BytesIO

from pypdf import PdfReader

from tests.helpers import API, complete, new_review, report, suggest
from tests.test_legal_flow import auto_submission, suitable_review
from tests.test_run_events import ev, post


def pdf_text(response):
    assert response.status_code == 200
    return '\n'.join(p.extract_text() for p in PdfReader(BytesIO(response.content)).pages)


def test_events_permissions_and_limit(mkt, legal, admin, agent_http):
    _, run_id = new_review(mkt)
    for start in range(1, 301, 50):
        assert post(agent_http, run_id, [ev(i, 'ACCEPTED', None) for i in range(start, start + 50)]).json()['stored'] == 50
    assert post(agent_http, run_id, [ev(301, 'ACCEPTED', None)]).json()['rejected'][0]['seq'] == 301
    body = legal.get(f'{API}/review-runs/{run_id}/events').json()
    assert len(body['items']) == 300 and body['lastSeq'] == 300
    assert admin.get(f'{API}/review-runs/{run_id}/events').status_code == 403
    assert mkt.get(f'{API}/review-runs/{run_id}/events?afterSeq=-1').status_code == 400


def test_legal_pdf_without_events(mkt, legal, agent_http):
    rid, run_id = suitable_review(mkt, agent_http)
    sid = auto_submission(rid, run_id)
    text = pdf_text(legal.get(f'{API}/legal-submissions/{sid}/report.pdf'))
    assert '저장된 진행 기록이 없습니다' in text


def test_trace_sections_last_state_and_history():
    from app.reviews.report_trace import trace_sections
    node = {'chunkId': 'law:8', 'label': '제8조', 'title': '법률'}
    events = [
        ev(4, kind='SELECTED', data={'node': node, 'reason': 'GRAPH_LINKED'}),
        ev(2, kind='DROPPED', data={'node': node, 'reason': 'LOW_RELEVANCE'}),
        ev(3, kind='HOP', data={'from': node, 'relation': 'DEFINED_BY', 'to': {'chunkId': 'd:3', 'label': '시행령 제3조'}}),
        ev(1, 'QUERY_EXPANDED', None, data={'queries': [{'rule': 'original', 'text': '<광고> & 검색'}]}),
    ]
    sections = dict(trace_sections(events))
    assert any('그래프로 연결된 조항' in s for s in sections['선택한 근거'])
    assert not any('제8조' in s for s in sections['제외한 후보'])
    assert '<광고> & 검색' in '\n'.join(sections['검색어'])
    history = '\n'.join(sections['탐색 진행 기록'])
    assert '제8조 → 시행령 제3조' in history
    assert history.index('제외') < history.index('선택')
    assert '광고 문구와 관련이 적음' in history


def test_sparse_and_long_events_still_render(mkt, legal, agent_http):
    rid, run_id = suitable_review(mkt, agent_http)
    sid = auto_submission(rid, run_id)
    events = [
        ev(1, 'QUERY_EXPANDED', None, data={'queries': [None, {'text': '<태그> & 내용' * 300}]}),
        ev(2, 'CANDIDATES_FOUND', None, data={'candidates': 'unexpected'}),
        ev(3, kind='SELECTED', data={'node': {'chunkId': 'only-id', 'label': ['bad']}, 'reason': 'BEST_MATCH'}),
    ]
    assert post(agent_http, run_id, events).json()['stored'] == 3
    text = pdf_text(legal.get(f'{API}/legal-submissions/{sid}/report.pdf'))
    assert 'only-id' in text and '<태그>' in text


def test_recheck_detail_events_and_pdf_stay_with_report(mkt, legal, agent_http):
    rid, first = suitable_review(mkt, agent_http)
    sid = auto_submission(rid, first)
    assert post(agent_http, first, [ev(1, 'QUERY_EXPANDED', None, data={'queries': [{'rule': 'original', 'text': 'FIRST_TRACE'}]})]).json()['stored'] == 1
    legal.post(f'{API}/legal-submissions/{sid}/start')
    legal.post(f'{API}/legal-submissions/{sid}/opinion', json={'reason': '수정 필요'})
    suggestion = suggest(mkt, agent_http, rid)
    result = mkt.post(f'{API}/reviews/{rid}/ra-runs/{suggestion}/recheck')
    assert result.status_code == 202
    second = result.json()['runId']
    assert post(agent_http, second, [ev(1, 'QUERY_EXPANDED', None, data={'queries': [{'rule': 'original', 'text': 'SECOND_TRACE'}]})]).json()['stored'] == 1
    assert complete(agent_http, second, rid, report=report('SUITABLE')).status_code == 200
    sid2 = auto_submission(rid, second)
    for sub_id, expected, present, absent in [(sid, first, 'FIRST_TRACE', 'SECOND_TRACE'), (sid2, second, 'SECOND_TRACE', 'FIRST_TRACE')]:
        detail = legal.get(f'{API}/legal-submissions/{sub_id}').json()
        assert detail['reportRunId'] == expected
        events = legal.get(f"{API}/review-runs/{detail['reportRunId']}/events").json()
        assert events['items'][0]['data']['queries'][0]['text'] == present
        text = pdf_text(legal.get(f'{API}/legal-submissions/{sub_id}/report.pdf'))
        assert present in text and absent not in text
