"""저장된 진행 기록의 PDF용 표현. 화면 탭 구성과는 독립적이다.

최종 후보 상태는 seq 순서의 마지막 선택/제외를 따른다. 탐색 이력은
과거 제외와 재선택도 그대로 남긴다. 수집되지 않은 기록은 추측하지 않는다.
"""
import re
from typing import Any

from app.reviews.annex1_rows import ANNEX1_DOC, ANNEX1_ROWS

# 법무 화면(AI 탐색 과정 탭)과 같은 용어. 코드 뜻은 docs/백엔드/실시간_경로추적_진행기록_계약.md 사유 코드 표.
REASON_LABELS = {
    'LOW_RELEVANCE': '관련도 순위가 낮아 검토 대상에서 제외',
    'PRODUCT_CATEGORY_MISMATCH': '적용 대상 제품 유형이 다름',
    'MISSING_PRODUCT_INFO': '요건 판단에 필요한 제품 정보 부족',
    'CONDITION_NOT_MET': '조문의 적용 요건 불충족',
    'NOT_IN_FORCE': '기준일 현재 시행 중인 조문이 아님',
    'DUPLICATE': '같은 취지의 근거가 이미 채택됨',
    'OUT_OF_SLOTS': '근거 수 한도로 보고서에 싣지 않음',
    'NOT_RETAINED': '최종 근거로 채택되지 않음, 구체 사유 미기록',
    'ORIGIN_NOT_SELECTED': '출발 조문이 채택되지 않아 연결 조문도 함께 배제',
    'OUT_OF_SCOPE': '검토 범위 밖의 자료',
    'SOURCE_UNVERIFIABLE': '원문을 확인할 수 없어 채택 보류',
    'GRAPH_ERROR': '시스템 오류로 확인하지 못함, 재확인 필요',
    'BEST_MATCH': '광고 표현과 관련도가 가장 높음',
    'GRAPH_LINKED': '채택 조문과 연결된 조문',
}
# DEFINED_BY: 같은 위반 유형을 정한 법 제8조제1항 호 ↔ 시행령 별표 1 행 (src/retrieval/graph_expansion.py)
RELATION_LABELS = {'DEFINED_BY': '대응 조문', 'REFERENCES': '인용 조문', 'PART_OF': '상위 조문'}
CANDIDATES_HEADING = '관련 법령·사례 조사'
CANDIDATES_NOTE = '검색으로 찾은 후보의 문서별 건수입니다. AI가 실제로 검토한 조문은 아래 조문 검토에 있습니다.'
# (진행 기록 step, 화면 단계 이름) — 화면 순서와 같다
STEPS = [
    ('ACCEPTED', '검토 접수'), ('QUERY_EXPANDED', '검색어 정리'),
    ('CANDIDATES_FOUND', CANDIDATES_HEADING), ('LEGAL_TRACE', '조문 검토'),
    ('EVIDENCE_SELECTED', '적용 법조 확정'), ('JUDGED', '판단'),
]
# 위반 유형 이름 (data/ontology_validation/law_violation_mapping.json)
VIOLATION_NAMES = {
    '1-가': '질병·질병군 발생 예방 내용',
    '1-나': '질병·질병군 치료효과 내용',
    '1-다': '질병 징후·증상 예방·치료효과',
    '1-라': '질병정보 활용 질병 연관성 암시',
    '2-가': '의약품 전용 명칭(한약 처방명 포함) 사용',
    '2-나': '의약품에 포함된다는 내용',
    '2-다': '의약품 대체 가능 내용',
    '2-라': '의약품 효능·질병치료효과 증대 내용',
    '3': '건강기능식품 오인',
    '4-가': '허가·신고·보고 사항과 다른 표현',
    '4-나': '미인정 기능성 표현(건기식)',
    '4-다': '제2조 각 호 사항을 사실과 다르게 표현',
    '4-라': '신체 기능·작용·효과·효능 표현',
    '4-마': '수상·인증·보증·선정·특허 사실과 다른 표현',
    '5-가': '공인되지 않은 제조방법 연구·발견 인용',
    '5-나': '사료·원재료 효능을 식품 효능으로 오인',
    '5-다': '감사장·체험기·한방·특수제법 등 현혹',
    '5-라': '의사·약사·교수 등 보증·추천·사용 표현',
    '5-마': '외국어 남용 등 외국 제품·기술 제휴 혼동',
    '5-바': '조제유류 용기·포장 유아·여성 사진·그림',
    '5-사': '조제유류 모유 동등·우수 오인',
    '5-아': '인정사항 일부 삭제·변경으로 기능·효과 오인',
    '5-자': '미인정 기능성을 인정된 것처럼 표현',
    '5-차': '이온수·생명수·약수 등 추상적 용어',
    '5-카': '금지 식품첨가물 무첨가 강조로 오인',
    '6': '다른 업체·제품 비방',
    '7-가': '비교대상·기준·방법이 부적정한 비교',
    '7-나': '미사용 원재료·성분 강조로 간접 차별',
    '8': '사행심 조장·음란 표현',
    '법8-1-9': '타 물품 상호·상표·용기 오인·혼동',
    '법8-1-10': '심의 미이행 광고',
}
STEP_OF = {'JUDGING': 'JUDGED'}
STATUS_LABELS = {'FAILED': '실패', 'SKIPPED': '건너뜀'}


def _text(value: Any, fallback: str = '') -> str:
    return value if isinstance(value, str) and value.strip() else fallback


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _rows(value: Any) -> list[dict]:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


_PAGE = re.compile(r'^page (\d+)(?:,\s*lines? [\d-]+)?$', re.I)
_ROW = re.compile(r'^(.*?)\s*/\s*원본 줄 (\d+)-(\d+)$')
# 같은 종류의 탐색 기록이 이만큼 연달아 나오면 한 줄로 묶는다 (화면과 같은 기준)
GROUP_MIN = 3


# 원문 추출 때 생긴 것으로 확인된 띄어쓰기 오류만 고친다 (화면 evidenceFormat.ts cleanLawText와 같은 목록)
# 화면 evidenceFormat.ts의 SPACING_FIXES와 같은 목록 (12/23 새 청킹 자료에서 확인해 넓힘). 확인된 끊김만 붙인다
_SPACING_FIXES = [
    (re.compile(r'표 시 (된|량)'), r'표시\1'),
    (re.compile(r'표 시(?=\s*(?:[ㆍ·:]|대상))'), '표시'),
    (re.compile(r'광 고(?=\s*[ㆍ·:]|물)'), '광고'),
    (re.compile(r'([ㆍ·]\s*)광 고 가'), r'\1광고가'),
    (re.compile(r'공 정(?=거래위원회|하고)'), '공정'),
    (re.compile(r'공정거래위원회 는'), '공정거래위원회는'),
]


def clean_law_text(text: str) -> str:
    for pattern, fix in _SPACING_FIXES:
        text = pattern.sub(fix, text)
    return text


HO_NAMES = {'1': '질병 예방 및 치료', '2': '의약품으로 오인', '3': '건강기능식품으로 오인', '4': '거짓 및 과장',
            '5': '소비자 기만', '6': '다른 업체 비방', '7': '부당한 비교', '8': '사행심 조장 및 음란'}


def annex_place(chunk_id: str, *, topic: bool = False) -> str:
    """시행령 별표 1 행이면 '별표 1 제5호 사목'(topic이면 뜻도 붙임), 아니면 ''. 별표 행 번호는 원문 줄이 아니라 이 표로 호·목을 찾는다 (화면 annexClause와 같음)."""
    parts = (chunk_id or '').split(':')
    if len(parts) < 3 or parts[0] != ANNEX1_DOC or parts[1] != 'B001':
        return ''
    code = ANNEX1_ROWS.get(parts[2], '')
    if not code:
        return ''
    if code.startswith('비고'):
        number = code.partition('-')[2]
        name, meaning = (f'별표 1 비고 제{number}호' if number else '별표 1 비고'), '부당 광고로 보지 않는 예외'
    else:
        ho, _, mok = code.partition('-')
        name = f'별표 1 제{ho}호' + (f' {mok}목' if mok else '')
        meaning = (VIOLATION_NAMES.get(code, '') if mok else '') or HO_NAMES.get(ho, '')
    return f'{name} ‘{meaning}’' if topic and meaning else name


def readable_reason(reason: str, sources: list[dict]) -> str:
    """AI 판단 문장의 검색 이름표('별표 1 / 원본 줄 18-19')를 근거 칸과 같은 이름(「시행령」 별표 1)으로 (화면 readableReason과 같음)."""
    for source in sources:
        ref, title = source.get('reference') or '', source.get('title') or ''
        if ref and title:
            name = f'「{title}」 {annex_place(source.get("chunkId") or "") or pretty_label(ref)}'
            reason = reason.replace(f"'{ref}'", name).replace(ref, name)
    return _pretty_text(reason)


def pretty_label(label: str) -> str:
    """검색 색인 위치 표시를 읽기 쉽게: 'page 203, lines 19-21' → '203쪽', '별표 2 / 원본 줄 88-92' → '별표 2'.

    12/31: 원본 파일의 줄 번호(행)는 사람이 봐도 뜻이 없어 뺀다 (화면 runEvents.ts prettyLabel과 같음, 12/29 화면만 고쳐 PDF에 남아 있었음).
    시행령 별표 1은 annex_place가 호·목 이름으로 바꾼다."""
    text = label.strip()
    if page := _PAGE.match(text):
        return f'{page.group(1)}쪽'
    if row := _ROW.match(text):
        return row.group(1) or text
    return text


def _pretty_text(text: str) -> str:
    text = re.sub(r'page (\d+), lines? [\d-]+', r'\1쪽', text, flags=re.I)
    return re.sub(r'\s*/\s*원본 줄 \d+-\d+', '', text)  # 줄 번호는 뺀다 (pretty_label과 같음)


def _titles(events: list[dict]) -> dict[str, str]:
    """chunkId → 문서 이름. 후보 목록 기록에는 문서 이름이 없어서 다른 기록에서 찾아 쓴다."""
    titles: dict[str, str] = {}
    for event in events:
        data = _dict(event.get('data'))
        nodes = [data.get('node'), data.get('from'), data.get('to')]
        for key in ('candidates', 'selected', 'nodes'):
            nodes.extend(_rows(data.get(key)))
        for node in map(_dict, nodes):
            if _text(node.get('chunkId')) and _text(node.get('title')):
                titles[node['chunkId']] = node['title']
    return titles


def _node(value: Any, titles: dict[str, str] | None = None, *, title: bool = True) -> str:
    """쪽 번호만 있는 이름표는 문서 이름을 꼭 붙이고, title이면 조문에도 붙인다."""
    node = _dict(value)
    raw = _text(node.get('label'), _text(node.get('chunkId'), '이름 없는 근거'))
    heading = _text(node.get('title')) or (titles or {}).get(_text(node.get('chunkId')), '')
    label = annex_place(_text(node.get('chunkId')), topic=True) or pretty_label(raw)
    return f'「{heading}」 {label}' if heading and heading != raw and (title or _PAGE.match(raw.strip())) else label


def _reason(data: dict, fallback: str = '사유 기록 없음') -> str:
    label = REASON_LABELS.get(_text(data.get('reason')), fallback)
    detail = _text(data.get('detail'))
    return f'{label}, {_pretty_text(detail)}' if detail else label


def _trace_line(kind: str, data: dict, titles: dict[str, str]) -> str:
    node = data.get('node')
    if kind == 'LOOKING':
        return f'{_node(node, titles)}의 연결 조문 조회'
    if kind == 'HOP':
        relation = RELATION_LABELS.get(_text(data.get('relation')), '연결 조문')
        return f"{_node(data.get('from'), titles, title=False)}의 {relation} {_node(data.get('to'), titles, title=False)} 확인"
    if kind == 'EXAMINING':
        return f'{_node(node, titles, title=False)} 적용 여부 검토'
    if kind == 'DROPPED':
        return f'{_node(node, titles, title=False)} 배제 ({_reason(data)})'
    if kind == 'SELECTED':
        return f"{_node(node, titles, title=False)} 채택 ({_reason(data, '최종 근거')})"
    if kind == 'FOUND':
        return f"후보 {len(_rows(data.get('nodes')))}건 발견"
    if kind == 'VIOLATION_CANDIDATE':
        return f"위반 유형 {_text(data.get('code'))} 해당 가능성 ({_node(node, titles, title=False)})"
    return ''


def _group_key(event: dict) -> str:
    kind = event.get('kind')
    if kind == 'EXAMINING':
        return 'E'
    if kind == 'DROPPED':
        return 'D:' + _text(_dict(event.get('data')).get('reason'))
    return 'S' if kind == 'SELECTED' else ''


def _group_lines(run: list[dict], titles: dict[str, str]) -> list[str]:
    """연달아 나온 같은 종류 기록 → 요약 한 줄. 채택은 이름도 적고, 검토·배제 후보는 건수만 남긴다 (근거 검토표에는 채택만)."""
    first = _dict(run[0].get('data'))
    count = len(run)
    kind = run[0].get('kind')
    if kind == 'EXAMINING':
        return [f'후보 {count}건 적용 여부 검토']
    if kind == 'DROPPED':
        return [f"{count}건 배제 ({REASON_LABELS.get(_text(first.get('reason')), '기타 사유')})"]
    return [f'{count}건 채택'] + [
        f"  - {_node(_dict(event.get('data')).get('node'), titles)} ({_reason(_dict(event.get('data')), '최종 근거')})"
        for event in run]


def _judged(data: dict) -> str:
    decision = _text(data.get('decision'))
    if decision == 'UNSUITABLE':
        code = _text(data.get('violationCode'))
        name = VIOLATION_NAMES.get(code)
        return '부적합 의심' + (f', 위반 유형 {code}' + (f'({name})' if name else '') if code else '')
    return {'SUITABLE': '적합'}.get(decision, '판정 완료')


def trace_sections(events: list[dict]) -> list[tuple[str, list[str]]]:
    """event_view 형식 → 법무 화면과 같은 순서: 근거 검토표, 단계별 검토 과정."""
    states: dict[str, tuple[bool, str, str]] = {}  # chunkId → (채택, 이름, 사유 코드)
    cited: set[str] = set()
    lines: dict[str, list[str]] = {step: [] for step, _ in STEPS}
    titles = _titles(events)
    pending: list[dict] = []  # 묶기를 기다리는 같은 종류 탐색 기록

    def flush() -> None:
        if len(pending) >= GROUP_MIN:
            lines['LEGAL_TRACE'].extend(_group_lines(pending, titles))
        else:
            for item in pending:
                line = _trace_line(item.get('kind'), _dict(item.get('data')), titles)
                if line:
                    lines['LEGAL_TRACE'].append(line)
        pending.clear()

    for event in sorted(events, key=lambda row: row['seq']):
        step = STEP_OF.get(event.get('step'), event.get('step'))
        kind = event.get('kind')
        data = _dict(event.get('data'))
        out = lines.get(step)
        if out is None:
            continue
        if event.get('status') in ('FAILED', 'SKIPPED'):
            error = _text(data.get('errorCode'), _text(data.get('code')))
            out.append(f"{STATUS_LABELS[event['status']]}" + (f' ({error})' if error else ''))
            continue
        if step == 'ACCEPTED':
            out.append('접수 완료')
        elif step == 'QUERY_EXPANDED':
            for query in _rows(data.get('queries')):
                text = _text(query.get('text'))
                if text:
                    out.append(f"{'광고 문구' if _text(query.get('rule')) == 'original' else '확장 검색어'}: {text}")
        elif step == 'CANDIDATES_FOUND':
            target = {'CASE': '사례'}.get(_text(data.get('target')), '법령')
            candidates = _rows(data.get('candidates'))
            counts: dict[str, int] = {}
            for candidate in candidates:
                heading = _text(candidate.get('title')) or titles.get(_text(candidate.get('chunkId')), '')
                name = f'「{heading}」' if heading else _node(candidate, titles)
                counts[name] = counts.get(name, 0) + 1
            summary = ', '.join(f'{name} {n}건' if n > 1 else name for name, n in counts.items())
            out.append(f'{target} {len(candidates)}건' + (f': {summary}' if summary else ''))
        elif step == 'LEGAL_TRACE':
            if kind in ('SELECTED', 'DROPPED'):
                node = _dict(data.get('node'))
                chunk_id = _text(node.get('chunkId'))
                if chunk_id:
                    adopted = kind == 'SELECTED'
                    states[chunk_id] = (adopted, _node(node, titles), _text(data.get('reason')))
            if pending and _group_key(event) != _group_key(pending[0]):
                flush()
            if _group_key(event):
                pending.append(event)
            else:
                line = _trace_line(kind, data, titles)
                if line:
                    out.append(line)
        elif step == 'EVIDENCE_SELECTED':
            for candidate in _rows(data.get('selected')):
                kind_label = '사례' if _text(candidate.get('kind')) == 'CASE' else '법령'
                out.append(f'{kind_label}: {_node(candidate, titles)}')
                chunk_id = _text(candidate.get('chunkId'))
                # 앞선 채택 기록의 구체 사유는 유지한다.
                if chunk_id and not states.get(chunk_id, (False,))[0]:
                    states[chunk_id] = (True, _node(candidate, titles), '')
        elif event.get('step') == 'JUDGED':
            out.append(_judged(data))
            cited.update(_text(item) for item in data.get('citedIds') or [] if _text(item))
    flush()
    # 근거 검토표에는 채택한 근거만, 화면 뱃지와 같은 표시로 (배제 후보는 검토 과정에 건수로 남는다)
    rows = [(chunk_id in cited, reason == 'GRAPH_LINKED', label)
            for chunk_id, (adopted, label, reason) in states.items() if adopted]
    table = [f"[{'판정 인용·' if is_cited else ''}{'연결 조문' if linked else '직접 검색'}] {label}"
             for is_cited, linked, label in sorted(rows, key=lambda row: (not row[0], row[1]))]
    return [('근거 검토표', table)] + [(title, lines[step]) for step, title in STEPS]
