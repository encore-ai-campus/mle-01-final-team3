"""v5.7: 법무 보고서에 고정된 실행의 기록을 PDF에 보존한다."""
import re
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
    assert [title for title, _ in trace_sections(events)] == ['근거 검토표', '검토 접수', '검색어 정리', '관련 법령·사례 조사', '조문 검토', '적용 법조 확정', '판단']
    assert sections['근거 검토표'] == ['[연결 조문] 「법률」 제8조']
    assert '광고 문구: <광고> & 검색' in sections['검색어 정리']
    history = '\n'.join(sections['조문 검토'])
    assert '제8조의 대응 조문 시행령 제3조 확인' in history
    assert history.index('배제') < history.index('채택')
    assert '관련도 순위가 낮아 검토 대상에서 제외' in history


def test_trace_sections_failed_step_and_evidence():
    from app.reviews.report_trace import trace_sections
    events = [
        ev(1, 'EVIDENCE_SELECTED', None, data={'selected': [{'chunkId': 'c:1', 'label': '사례 1', 'kind': 'CASE'}]}),
        {**ev(2, 'JUDGING', None, data={'errorCode': 'TIMEOUT'}), 'status': 'FAILED'},
        ev(3, 'JUDGING', None),
    ]
    sections = dict(trace_sections(events))
    assert sections['근거 검토표'] == ['[직접 검색] 사례 1']
    assert sections['적용 법조 확정'] == ['사례: 사례 1']
    assert sections['판단'] == ['실패 (TIMEOUT)']
    judged = dict(trace_sections([ev(1, 'JUDGED', None, data={'decision': 'UNSUITABLE', 'violationCode': '1-가'})]))
    assert judged['판단'] == ['부적합 의심, 위반 유형 1-가(질병·질병군 발생 예방 내용)']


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


def test_trace_sections_groups_repeated_lines_with_readable_names():
    from app.reviews.report_trace import trace_sections
    doc = '건강기능식품의 기준 및 규격'
    pages = [{'chunkId': f'kfs:{n}', 'label': f'page {n}, lines 1-9', 'title': doc} for n in (203, 117, 130)]
    annex = {'chunkId': 'annex:17', 'label': '별표 1 / 원본 줄 17-17', 'title': '식품 등의 표시ㆍ광고에 관한 법률 시행령'}
    events = [{'seq': 1, 'step': 'CANDIDATES_FOUND', 'status': 'DONE',
               'data': {'target': 'LAW', 'candidates': [{'chunkId': p['chunkId'], 'label': p['label']} for p in pages]}}]
    events += [{'seq': 2 + i, 'step': 'LEGAL_TRACE', 'kind': 'EXAMINING', 'status': 'DONE', 'data': {'node': p}} for i, p in enumerate(pages)]
    events += [{'seq': 5 + i, 'step': 'LEGAL_TRACE', 'kind': 'DROPPED', 'status': 'DONE',
                'data': {'node': p, 'reason': 'NOT_RETAINED'}} for i, p in enumerate(pages)]
    events.append({'seq': 8, 'step': 'LEGAL_TRACE', 'kind': 'SELECTED', 'status': 'DONE', 'data': {'node': annex, 'reason': 'BEST_MATCH'}})
    sections = dict(trace_sections(events))
    assert sections['관련 법령·사례 조사'] == [f'법령 3건: 「{doc}」 3건']
    assert sections['조문 검토'] == [
        '후보 3건 적용 여부 검토',
        '3건 배제 (최종 근거로 채택되지 않음, 구체 사유 미기록)',
        '별표 1 채택 (광고 표현과 관련도가 가장 높음)',  # 12/31: 원본 줄 번호(행)는 빼고 화면과 같게
    ]
    assert not any('203쪽' in row for row in sections['근거 검토표'])  # 배제 후보는 검토표에 없음
    assert not any('page ' in line for lines in sections.values() for line in lines)
    assert not any(re.search(r'\d행', line) for lines in sections.values() for line in lines)  # 원본 줄 번호(행) 없음


def test_clean_law_text_fixes_only_known_spacing_errors():
    from app.reviews.report_trace import clean_law_text
    assert clean_law_text('예방ㆍ치료 효과가 있다는 내용의 표 시ㆍ광고') == '예방ㆍ치료 효과가 있다는 내용의 표시ㆍ광고'
    assert clean_law_text('제7조 및 제9조에 따라 할 수 있다') == '제7조 및 제9조에 따라 할 수 있다'
    # 12/23 새 청킹 자료에서 찾은 것 (화면 evidenceFormat.test.ts와 같음)
    assert clean_law_text('품 목 표 시 된 양') == '품 목 표시된 양'
    assert clean_law_text('⑤ 공 정거래위원회 는 표 시ㆍ광 고 가') == '⑤ 공정거래위원회는 표시ㆍ광고가'
    assert clean_law_text('1. 광 고물ㆍ광고시설물') == '1. 광고물ㆍ광고시설물'
    assert clean_law_text('좋은 광 고 문구') == '좋은 광 고 문구'


def test_readable_reason_uses_evidence_names():
    from app.reviews.report_trace import readable_reason
    sources = [{'title': '식품 등의 표시ㆍ광고에 관한 법률 시행령', 'reference': '별표 1 / 원본 줄 18-19'}]
    text = "이는 법령 '별표 1 / 원본 줄 18-19'에 따라 불법적입니다. 'page 3, lines 1-2'도 참고"
    assert readable_reason(text, sources) == '이는 법령 「식품 등의 표시ㆍ광고에 관한 법률 시행령」 별표 1에 따라 불법적입니다. \'3쪽\'도 참고'


def test_annex_place_names_decree_annex_rows_by_clause():
    from app.reviews.report_trace import annex_place, readable_reason
    assert annex_place('426e03491e10c123:B001:R030') == '별표 1 제5호 사목'
    assert annex_place('426e03491e10c123:B001:R030', topic=True) == '별표 1 제5호 사목 ‘조제유류 모유 동등·우수 오인’'
    assert annex_place('426e03491e10c123:B001:R012', topic=True) == '별표 1 제3호 ‘건강기능식품으로 오인’'
    assert annex_place('296150b7d07cdce2:B001:R052') == ''
    source = {'reference': '별표 1 / 원본 줄 84-85', 'title': '시행령', 'chunkId': '426e03491e10c123:B001:R030'}
    assert readable_reason("'별표 1 / 원본 줄 84-85'에 해당", [source]) == '「시행령」 별표 1 제5호 사목에 해당'


def test_review_table_puts_judge_cited_evidence_first():
    from app.reviews.report_trace import trace_sections
    law = {'chunkId': 'law:8', 'label': '제8조', 'title': '법률'}
    annex = {'chunkId': 'law:9', 'label': '제9조', 'title': '법률'}
    events = [
        ev(1, kind='SELECTED', data={'node': law, 'reason': 'BEST_MATCH'}),
        ev(2, kind='SELECTED', data={'node': annex, 'reason': 'GRAPH_LINKED'}),
        ev(3, 'JUDGED', None, data={'decision': 'SUITABLE', 'citedIds': ['law:9']}),
    ]
    assert dict(trace_sections(events))['근거 검토표'] == ['[판정 인용·연결 조문] 「법률」 제9조', '[직접 검색] 「법률」 제8조']


def test_pretty_label_drops_source_row_numbers_for_every_annex():
    """12/31: 시행령 별표 1이 아닌 별표도 '88~92행'처럼 원본 줄 번호가 남지 않는다 (화면 prettyLabel과 같음)."""
    from app.reviews.report_trace import pretty_label, readable_reason
    assert pretty_label('별표 2 / 원본 줄 88-92') == '별표 2'
    assert pretty_label('별표 1 / 원본 줄 20-23') == '별표 1'
    sources = [{'title': '식품등의 부당한 표시 또는 광고의 내용 기준', 'reference': '별표 1 / 원본 줄 20-23'}]
    assert readable_reason("'별표 1 / 원본 줄 20-23'에 해당", sources) == '「식품등의 부당한 표시 또는 광고의 내용 기준」 별표 1에 해당'
