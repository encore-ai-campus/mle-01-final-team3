"""저장된 진행 기록의 PDF용 표현. 화면 탭 구성과는 독립적이다.

최종 후보 상태는 seq 순서의 마지막 선택/제외를 따른다. 탐색 이력은
과거 제외와 재선택도 그대로 남긴다. 수집되지 않은 기록은 추측하지 않는다.
"""
from typing import Any

REASON_LABELS = {
    'LOW_RELEVANCE': '광고 문구와 관련이 적음',
    'PRODUCT_CATEGORY_MISMATCH': '제품 분류와 맞지 않음',
    'MISSING_PRODUCT_INFO': '판단에 필요한 제품 정보가 없음',
    'CONDITION_NOT_MET': '조항의 적용 조건에 해당하지 않음',
    'NOT_IN_FORCE': '기준일에 시행 중이 아님',
    'DUPLICATE': '같은 내용의 근거가 이미 있음',
    'OUT_OF_SLOTS': '근거 개수 한도를 넘음',
    'NOT_RETAINED': '최종 근거 목록에 남지 않음',
    'ORIGIN_NOT_SELECTED': '연결된 출발 조항이 근거로 뽑히지 않음',
    'OUT_OF_SCOPE': '검색 범위에 해당하지 않음',
    'SOURCE_UNVERIFIABLE': '원문을 확인할 수 없음',
    'GRAPH_ERROR': '그래프 후보를 처리하지 못함',
    'BEST_MATCH': '광고 문구와 가장 잘 맞음',
    'GRAPH_LINKED': '그래프로 연결된 조항',
}
STEP_LABELS = {
    'ACCEPTED': '심의 작업 접수', 'QUERY_EXPANDED': '검색어 확장',
    'CANDIDATES_FOUND': '후보 근거 검색', 'LEGAL_TRACE': '법령 탐색',
    'EVIDENCE_SELECTED': '근거 확정', 'JUDGING': 'AI 판정', 'JUDGED': 'AI 판정 결과',
}
STATUS_LABELS = {'STARTED': '시작', 'DONE': '완료', 'SKIPPED': '건너뜀', 'FAILED': '실패'}


def _text(value: Any, fallback: str = '') -> str:
    return value if isinstance(value, str) and value.strip() else fallback


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _rows(value: Any) -> list[dict]:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _node(value: Any, *, title: bool = True) -> str:
    node = _dict(value)
    label = _text(node.get('label'), _text(node.get('chunkId'), '이름 없는 근거'))
    heading = _text(node.get('title'))
    return f'{heading} {label}' if title and heading and heading != label else label


def _reason(data: dict) -> str:
    reason = _text(data.get('reason'))
    label = REASON_LABELS.get(reason, reason or '사유 기록 없음')
    detail = _text(data.get('detail'))
    return f'{label} ({detail})' if detail else label


def trace_sections(events: list[dict]) -> list[tuple[str, list[str]]]:
    """event_view 형식 → 선택, 제외, 검색어, seq 순서 탐색 기록."""
    states: dict[str, tuple[str, str]] = {}
    queries, history = [], []
    for event in sorted(events, key=lambda row: row['seq']):
        step, kind = event.get('step'), event.get('kind')
        data = _dict(event.get('data'))
        node = _dict(data.get('node'))
        status = STATUS_LABELS.get(event.get('status'), '')
        description = f"{STEP_LABELS.get(step, step)}: {status}"
        if step == 'QUERY_EXPANDED':
            for query in _rows(data.get('queries')):
                text = _text(query.get('text'))
                if text:
                    rule = _text(query.get('rule'))
                    queries.append(f"{'원문' if rule == 'original' else '확장 검색어'}: {text}")
        elif step == 'CANDIDATES_FOUND':
            target = {'LAW': '법령', 'CASE': '사례'}.get(_text(data.get('target')), '근거')
            candidates = _rows(data.get('candidates'))
            description = f'{target} 후보 검색: {status}'
            if candidates:
                description += '\n' + '\n'.join(_node(candidate) for candidate in candidates)
        elif step == 'LEGAL_TRACE':
            if kind in ('SELECTED', 'DROPPED'):
                label = f'{_node(node)} — {_reason(data)}'
                chunk_id = _text(node.get('chunkId'))
                if chunk_id:
                    states[chunk_id] = (kind, label)
                description = f"{'선택' if kind == 'SELECTED' else '제외'}: {label}"
            elif kind == 'HOP':
                relation = {'REFERENCES': '인용 조항', 'DEFINED_BY': '연결 조항', 'PART_OF': '상위 조항'}.get(_text(data.get('relation')), '연결')
                description = f"{_node(data.get('from'), title=False)} → {_node(data.get('to'), title=False)} ({relation})"
                titles = [ _text(_dict(data.get(side)).get('title')) for side in ('from', 'to') ]
                if any(titles):
                    description += '\n' + ' → '.join(titles)
            elif kind in ('LOOKING', 'EXAMINING'):
                description = f"{_node(node)}: {'찾는 중' if kind == 'LOOKING' else '검토 중'}"
            elif kind == 'FOUND':
                description = '발견한 후보: ' + ', '.join(_node(n) for n in _rows(data.get('nodes')))
            elif kind == 'VIOLATION_CANDIDATE':
                description = f"위반 유형 해당 가능성: {_text(data.get('code'))} {_node(node)}"
        elif step == 'EVIDENCE_SELECTED':
            selected = _rows(data.get('selected'))
            description += '\n' + '\n'.join(_node(n) for n in selected)
            for candidate in selected:
                chunk_id = _text(candidate.get('chunkId'))
                if chunk_id:
                    # 동일 선택의 구체 사유는 앞선 SELECTED 기록에서 유지한다.
                    previous = states.get(chunk_id)
                    if previous is None or previous[0] != 'SELECTED':
                        states[chunk_id] = ('SELECTED', _node(candidate))
        elif step == 'JUDGED':
            decision = _text(data.get('decision'))
            if decision:
                description += ': ' + {'SUITABLE': '적합', 'UNSUITABLE': '부적합'}.get(decision, decision)
            if _text(data.get('violationCode')):
                description += f" / 위반 유형 {data['violationCode']}"
            cited = data.get('citedIds')
            if isinstance(cited, list):
                description += '\n인용 근거: ' + ', '.join(c for c in cited if isinstance(c, str))
        error = _text(data.get('errorCode'), _text(data.get('code')))
        if event.get('status') in ('FAILED', 'SKIPPED') and error:
            description += f' ({error})'
        history.append(f"{event['seq']}. {description.strip()}")
    return [
        ('선택한 근거', [label for kind, label in states.values() if kind == 'SELECTED']),
        ('제외한 후보', [label for kind, label in states.values() if kind == 'DROPPED']),
        ('검색어', queries),
        ('탐색 진행 기록', history),
    ]
