"""guarded_v10: guarded_v9 + 별표 1 제4호·제7호 가설 질의 (광고 문구 패턴 → 별표 문장 질의).

배경(docs/experiments/search_first_stage_diagnosis_2026-12-06.md §7): 4호(거짓·과장)·7호(부당 비교) 목 행은
판정 행 순위 10위 밖에서 자주 놓쳤다. train 88건에서 4·7호를 놓친 21행 중 15행은 v8 가설 질의가 하나도 켜지지
않았다. "다른 회사 김치보다", "장관상을 받은", "착즙액 80 mL" 같은 표현에 맞는 규칙이 없었다.

추가 규칙 (모두 좁은 가설: 상위 3개를 판정 행 목록 앞에 두고 구체 행으로 예약한다)
  - factual_content      수치·단위 진술 → 4호 가목(허가·신고 사항과 다르게)·다목(사실과 다른 내용)
  - award_certification  수상·인증·특허 → 4호 마목. v8 unsupported_award 질의를 대신한다
  - comparison_target    '다른·어느·시중 … 보다' 비교 → 7호 가목(비교대상·기준 불명확)
질의 문장은 별표 1 해당 목 문장에서 만들었다. 정답·청크 ID는 쓰지 않는다.
새 규칙은 질병 예방·치료 가설 다음, 기존 가설보다 앞에 두고(factual, award, comparison 순) 3개로 자른다.
"""
from __future__ import annotations

import re

from src.retrieval.legal_query_expansion import LegalQuery
from src.retrieval.legal_recall_v8 import NARROW_RULES as V8_NARROW_RULES, _PRIORITY_RULES, hypothesis_queries

STRATEGY_VERSION = "ad-copy-legal-v10-annex4-7-hypotheses"

_RULES = (  # 이 순서대로 앞에 놓인다
    ("factual_content", re.compile(r"\d+(?:\.\d+)?(?:%|mg|㎎|g|kg|mL|ml|㎖|L|μg|㎍|kcal|개월|년)"),
     "허가받거나 신고한 원재료 함량 사항과 다르게 표현하거나 사실과 다른 내용으로 표현하는 거짓 과장된 표시 광고"),
    ("award_certification", re.compile(r"상을?받|장관상|청장상|처장상|수상|인증|선정|특허|보증"),
     "정부 또는 관련 공인기관의 수상 인증 보증 선정 특허와 관련하여 사실과 다른 내용으로 표현하는 표시 광고"),
    ("comparison_target", re.compile(r"(?:다른|어느|어떤|타|시중|일반|기존|경쟁)\w{0,12}?보다"),
     "비교표시 광고 비교대상 및 비교기준이 명확하지 않거나 비교내용 및 비교방법이 적정하지 않은 표시 광고"),
)
_REPLACES = {"award_certification": "unsupported_award"}
NARROW_RULES = V8_NARROW_RULES | {name for name, _, _ in _RULES}


def hypothesis_queries_v10(text: str, category: str) -> list[LegalQuery]:
    found = hypothesis_queries(text, category)
    compact = re.sub(r"\s+", "", text)
    added = [LegalQuery(name, query) for name, pattern, query in _RULES if pattern.search(compact)]
    replaced = {_REPLACES[q.rule] for q in added if q.rule in _REPLACES}
    found = [q for q in found if q.rule not in replaced]
    priority = [q for q in found if q.rule in _PRIORITY_RULES]
    rest = [q for q in found if q.rule not in _PRIORITY_RULES]
    return (priority + added + rest)[:3]
