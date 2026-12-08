"""guarded_v14: guarded_v13 + 별표 1 제1호·제2호·제6호 가설 질의 보강, 고시 '건강기능식품' 문구 조항 덧붙임.

배경(CP10 recovery 재변환, 2026-12-08): 부적합 31건의 필수 근거가 v8~v13 어느 전략에서도 검색되지 않았다.
23건은 가설 질의가 하나도 켜지지 않았고(증상 멈춤, 질병명 제품명·환자 대상, 약효 증대, 의약품 대체, 비방),
2건은 규칙은 켜졌지만 넓은 가설이라 판정 슬롯에 못 들었고, 6건은 고시 제2조제2호 세목이 판정 행 집합 밖이었다.

추가 규칙 (모두 좁은 가설: 상위 3개를 판정 행 목록 앞에 두고 구체 행으로 예약한다)
  - symptom_stop        증상 + 멈춤·사라짐 → 1호 다목(징후·증상 예방·치료)
  - disease_avoid       '걸리지 않' → 1호 가목(질병 예방). v8 disease_prevention과 같은 질의
  - disease_cure        질병명 + '낫게·고쳐' → 1호 나목(질병 치료). v8 disease_treatment와 같은 질의
  - disease_related_name 질병명 + 닥터·케어·진단·환자 대상 → 1호 라목(질병 관련 제품명 등으로 연관성 암시)
  - drug_potentiation   약효 + 배·높임·강화 → 2호 라목(의약품 효능 증대)
  - drug_substitute     약 이름 + 대신·대용·대체 → 2호 다목(의약품 대체)
  - medicine_sale       '의약품으로 판매·허가' → 2호 나목(의약품에 포함)
  - competitor_insult   경쟁사·타사 + 모욕 표현 → 6호(다른 업체 제품 비방)
  - hff_term            건강기능식품이 아닌 제품의 '건강기능식품' 문구 → 법 제8조제1항제3호(건강기능식품 오인)
질의 문장은 별표 1 해당 목 문장에서 만들었다. 정답·청크 ID는 쓰지 않는다.
새 규칙이 켜지면 같은 목을 가리키는 v8 넓은 규칙(symptom_relief, medicine_confusion)은 뺀다.
"""
from __future__ import annotations

import re

from src.retrieval.legal_query_expansion import LegalQuery
from src.retrieval.legal_recall_v10 import NARROW_RULES as V10_NARROW_RULES

STRATEGY_VERSION = "ad-copy-legal-v14-medical-claim-hypotheses"

_DISEASE = (r"(?:위염|장염|중이염|신장염|관절염|비염|피부염|아토피|간염|방광염|결막염|천식|당뇨|고혈압|치매|"
            r"백내장|녹내장|위궤양|변비|감기|독감|암)")
_DRUG = r"(?:의약품|해열제|소화제|진통제|수면제|수면약|감기약|위장약|혈압약|변비약|두통약|치료제|약)"
_SYMPTOM = r"(?:콧물|재채기|기침|가래|오한|발열|열|복통|두통|설사|가려움|통증|코막힘|몸살|구토|메스꺼움)"

_RULES = (  # 이 순서대로 앞에 놓인다
    ("medicine_sale", re.compile(r"의약품(?:으로|으로서)?(?:판매|허가|등록|분류)"),
     "의약품에 포함된다는 내용의 표시 광고"),
    ("drug_potentiation", re.compile(r"약효\w{0,8}?(?:\d+배|높|강화|증강|증대|배가)|"
                                     + _DRUG + r"\w{0,4}?(?:효과|효능)\w{0,6}?(?:\d+배|높|강화|증강|증대|배가)"),
     "의약품의 효능 또는 질병 치료의 효과를 증대시킨다는 내용의 표시 광고"),
    ("drug_substitute", re.compile(_DRUG + r"(?:은|는|을|를)?\w{0,10}?(?:대신|대용|대체)"),
     "의약품을 대체할 수 있다는 내용의 표시 광고"),
    ("symptom_stop", re.compile(_SYMPTOM + r"\w{0,12}?(?:멈|멎|사라|없애|없어|가라앉|뚝|그치|그쳐)"),
     "질병의 특징적인 징후 또는 증상에 예방 치료 효과가 있다는 내용의 표시 광고"),
    ("disease_related_name", re.compile(
        _DISEASE + r"\w{0,6}?(?:닥터|케어|진단|환자|잦은|앓는|있는분|을위한|를위한|을위해|를위해)|(?:닥터|케어)" + _DISEASE),
     "질병 및 그 징후 또는 증상과 관련된 제품명 학술자료 사진 등을 활용하여 질병과의 연관성을 암시하는 표시 광고"),
    ("disease_avoid", re.compile(r"걸리지않|안걸리"),
     "질병 또는 질병군의 발생을 예방한다는 내용의 표시 광고"),
    ("disease_cure", re.compile(_DISEASE + r"\w{0,4}?(?:을|를)?(?:낫게|고쳐|고치)|피부염\w{0,4}?낫게"),
     "질병 또는 질병군에 치료 효과가 있다는 내용의 표시 광고"),
    ("competitor_insult", re.compile(r"(?:경쟁사|타사|다른회사|다른업체|남의)\w{0,20}?(?:쓰레기|가치도없|최악|형편없|못먹|불량)"),
     "다른 업체나 다른 업체의 제품을 비방하는 표시 광고"),
)
# 새 규칙이 켜지면 빼는 v8 넓은 규칙 (같은 목을 더 좁게 가리킨다)
_REPLACES = {"symptom_stop": "symptom_relief", "medicine_sale": "medicine_confusion",
             "drug_substitute": "medicine_confusion", "drug_potentiation": "medicine_confusion",
             "disease_avoid": "disease_prevention", "disease_cure": "disease_treatment"}
NARROW_RULES = V10_NARROW_RULES | {name for name, _, _ in _RULES} | {"hff_term"}


# 일치 바로 뒤의 부정('대신하지 않습니다', '높이는 제품이 아닙니다')은 고지 문장이라 가설을 켜지 않는다.
_NEGATED_AFTER = re.compile(r"\w{0,6}?(?:않|아니|아닙|아닌|없습|금지|마세요|말고)")
_NO_NEGATION_CHECK = frozenset({"disease_avoid"})  # '걸리지 않' 자체가 부정형이다


def _affirmed(name: str, pattern: re.Pattern, compact: str) -> bool:
    for match in pattern.finditer(compact):
        if name in _NO_NEGATION_CHECK or not _NEGATED_AFTER.match(compact, match.end()):
            return True
    return False


HFF_TERM_RULE = ("hff_term", "건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고")


def medical_queries_v14(text: str, category: str, queries: list[LegalQuery], limit: int = 3) -> list[LegalQuery]:
    """새 규칙이 켜지면 기존 가설 앞에 둔다. 켜진 새 규칙이 없으면 기존 가설 그대로."""
    compact = re.sub(r"\s+", "", text)
    added = [LegalQuery(name, query) for name, pattern, query in _RULES if _affirmed(name, pattern, compact)]
    if hff_term_claim(text, category):
        added.append(LegalQuery(*HFF_TERM_RULE))
    if not added:
        return queries
    replaced = {_REPLACES[q.rule] for q in added if q.rule in _REPLACES}
    rest = [q for q in queries if q.rule not in replaced]
    return (added + rest)[:limit]


# 고시 제2조제2호 세목: '건강기능식품' 문구 사용. 판정 행 집합 밖이라 확장 질의로는 못 찾는다.
HFF_TERM_QUERY = "건강기능식품 문구나 도안을 사용한 표시 광고"
_HFF_NEGATION = re.compile(r"건강기능식품(?:이|은|는)?아닙|건강기능식품(?:이|은|는)?아닌|건강기능식품(?:이|은|는)?아니")


def hff_term_claim(text: str, category: str) -> bool:
    """건강기능식품이 아닌 제품이 '건강기능식품' 문구를 쓰는지 (부정 표현 '건강기능식품이 아닙니다'는 제외)."""
    compact = re.sub(r"\s+", "", text)
    return (category != "HEALTH_FUNCTIONAL_FOOD" and "건강기능식품" in compact
            and not _HFF_NEGATION.search(compact))
