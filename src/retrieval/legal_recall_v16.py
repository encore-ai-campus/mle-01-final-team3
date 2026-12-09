"""guarded_v16: guarded_v14 + 잔여 실패(CP10·CP11 재변환 21건) 가설 질의 보강.

배경(2026-12-09): v14에서도 정답 근거를 못 찾은 21건은 모두 v14 규칙이 하나도 켜지지 않았다.
  - 2-가 8건: 한약 처방명(총명탕·사물탕·경옥고 …)은 문장 의미 검색으로 잘 안 걸린다.
  - 1-다 10건: 증상 단어·서술어가 v14 목록 밖이다(낮춰요·줄이는·완화·뚫어 주는·더는 느껴지지 않는 …).
  - 1-라 2건: 질병명(식도염)·제품명 꾸밈말(솔루션)이 v14 목록 밖이다.
  - 2-나 1건: '의약품입니다' 단정 표현을 v14가 모른다.

추가 규칙 (v14 규칙은 그대로 두고 앞뒤로 더한다)
  - herbal_name          고시 별표 1(한약의 처방명 및 유사명칭) 표의 이름 일치 → 별표 1 제2호 가목
                         + 일치한 표 행 1개 덧붙임. 이름은 색인 청크 표에서 읽는다(목록을 코드에 적지 않음).
  - disease_symptom_relief 질병명 + (~으로 인한·~의 …) + 증상을 덜어 준다는 서술 → 1호 다목.
                         단어를 하나씩 더하지 않고 '질병명 앞 + 완화 서술 뒤' 문장 틀로 잡는다.
  - medicine_identity    '의약품입니다·의약품이다' 단정 → 2호 나목.
  - 질병명 목록 확장      흔한 질병명을 더하고(식도염·통풍·건선·편두통 …), 제품명 꾸밈말에 '솔루션'을 더한다.
질의 문장은 별표 1 해당 목 문장에서 만들었다. 정답·청크 ID는 쓰지 않는다.
"""
from __future__ import annotations

import re
from typing import Iterable

from src.retrieval.legal_query_expansion import LegalQuery
from src.retrieval.legal_recall_v14 import (
    HFF_TERM_RULE, NARROW_RULES as V14_NARROW_RULES, _NEGATED_AFTER, hff_term_claim,
)

STRATEGY_VERSION = "ad-copy-legal-v16-residual-medical-claims"

_DISEASE = (r"(?:위염|장염|중이염|신장염|관절염|비염|피부염|아토피|간염|방광염|결막염|천식|당뇨|고혈압|치매|"
            r"백내장|녹내장|위궤양|변비|감기|독감|암|"
            # v16 추가: 흔한 질병명
            r"식도염|위식도역류|통풍|건선|편두통|수족구|대상포진|폐렴|기관지염|인후염|편도염|축농증|구내염|치주염|"
            r"방광염|요로감염|습진|두드러기|류머티즘|골다공증|빈혈|고지혈증|협심증|뇌졸중|치질|우울증|불면증|갑상선)")
_DRUG = r"(?:의약품|해열제|소화제|진통제|수면제|수면약|감기약|위장약|혈압약|변비약|두통약|치료제|약)"
_SYMPTOM = r"(?:콧물|재채기|기침|가래|오한|발열|열|복통|두통|설사|가려움|통증|코막힘|몸살|구토|메스꺼움)"
# 증상을 덜어 준다는 서술 (어간 위주)
_RELIEF = (r"(?:멈|멎|사라|없애|없어|가라앉|뚝|그치|그쳐|줄이|줄여|줄어|낮춰|낮추|낮아|완화|뚫|덜어|덜해|진정|해소|"
           r"개선|효능|느껴지지않|반복되지않|나아|편해)")

_RULES = (  # 이 순서대로 앞에 놓인다 (v14와 같은 이름·질의, 패턴만 넓힘)
    ("medicine_sale", re.compile(r"의약품(?:으로|으로서)?(?:판매|허가|등록|분류)"),
     "의약품에 포함된다는 내용의 표시 광고"),
    ("medicine_identity", re.compile(r"(?:은|는|이|가)?의약품(?:입니다|이다|이에요|예요|임)"),
     "의약품에 포함된다는 내용의 표시 광고"),
    ("drug_potentiation", re.compile(r"약효\w{0,8}?(?:\d+배|높|강화|증강|증대|배가)|"
                                     + _DRUG + r"\w{0,4}?(?:효과|효능)\w{0,6}?(?:\d+배|높|강화|증강|증대|배가)"),
     "의약품의 효능 또는 질병 치료의 효과를 증대시킨다는 내용의 표시 광고"),
    ("drug_substitute", re.compile(_DRUG + r"(?:은|는|을|를)?\w{0,10}?(?:대신|대용|대체)"),
     "의약품을 대체할 수 있다는 내용의 표시 광고"),
    ("symptom_stop", re.compile(_SYMPTOM + r"\w{0,12}?(?:멈|멎|사라|없애|없어|가라앉|뚝|그치|그쳐)"),
     "질병의 특징적인 징후 또는 증상에 예방 치료 효과가 있다는 내용의 표시 광고"),
    ("disease_symptom_relief", re.compile(_DISEASE + r"\w{0,12}?" + _RELIEF),
     "질병의 특징적인 징후 또는 증상에 예방 치료 효과가 있다는 내용의 표시 광고"),
    ("disease_related_name", re.compile(
        _DISEASE + r"\w{0,6}?(?:닥터|케어|솔루션|진단|환자|잦은|앓는|있는분|을위한|를위한|을위해|를위해)"
        r"|(?:닥터|케어|솔루션)" + _DISEASE),
     "질병 및 그 징후 또는 증상과 관련된 제품명 학술자료 사진 등을 활용하여 질병과의 연관성을 암시하는 표시 광고"),
    ("disease_avoid", re.compile(r"걸리지않|안걸리"),
     "질병 또는 질병군의 발생을 예방한다는 내용의 표시 광고"),
    ("disease_cure", re.compile(_DISEASE + r"\w{0,4}?(?:을|를)?(?:낫게|고쳐|고치)|피부염\w{0,4}?낫게"),
     "질병 또는 질병군에 치료 효과가 있다는 내용의 표시 광고"),
    ("competitor_insult", re.compile(r"(?:경쟁사|타사|다른회사|다른업체|남의)\w{0,20}?(?:쓰레기|가치도없|최악|형편없|못먹|불량)"),
     "다른 업체나 다른 업체의 제품을 비방하는 표시 광고"),
)
HERBAL_RULE = ("herbal_name", "의약품에만 사용되는 명칭 한약의 처방명을 사용하는 표시 광고")
# 'disease_symptom_relief'는 'symptom_stop'과 같은 목이라 둘 다 켜지면 하나만 남긴다.
_SAME_ITEM = {"disease_symptom_relief": "symptom_stop", "medicine_identity": "medicine_sale"}
_REPLACES = {"symptom_stop": "symptom_relief", "disease_symptom_relief": "symptom_relief",
             "medicine_sale": "medicine_confusion", "medicine_identity": "medicine_confusion",
             "drug_substitute": "medicine_confusion", "drug_potentiation": "medicine_confusion",
             "herbal_name": "medicine_confusion",
             "disease_avoid": "disease_prevention", "disease_cure": "disease_treatment"}
NARROW_RULES = V14_NARROW_RULES | {name for name, _, _ in _RULES} | {HERBAL_RULE[0]}
_NO_NEGATION_CHECK = frozenset({"disease_avoid"})  # '걸리지 않' 자체가 부정형이다


def _affirmed(name: str, pattern: re.Pattern, compact: str) -> bool:
    """일치 바로 뒤의 부정('줄여 주지 않습니다')은 고지 문장이라 가설을 켜지 않는다 (v14와 같음)."""
    for match in pattern.finditer(compact):
        if name in _NO_NEGATION_CHECK or not _NEGATED_AFTER.match(compact, match.end()):
            return True
    return False


# ---- 한약 처방명 (고시 별표 1) -------------------------------------------------------------
_HERBAL_TITLE = "한약의 처방명"
_CELL = re.compile(r"│([^│]*)")
_SKIP = {"", "-", "(현행과같음)", "한약처방명", "한약처방명과유사명칭", "기타"}
# 이름 바로 뒤가 다른 말로 이어지면('성장환경', '진해고구마') 이름으로 보지 않는다.
_AFTER_NAME = re.compile(r"(?:$|[^가-힣]|이라|라는|라고|이란|은|는|이|가|을|를|의|와|과|로|으로|에|도|만|입니|이다|처럼|같은)")
_PAREN = re.compile(r"\(([^)]*)\)")
_ROW_SUFFIX = re.compile(r":R\d+$")


def _name_variants(raw: str) -> set[str]:
    """'공진(신)단' → 공진단·공신단, '(가감)보아탕' → 보아탕·가감보아탕, '육미지황탕(환)' → 육미지황탕·육미지황환."""
    match = _PAREN.search(raw)
    if not match:
        return {raw}
    before, inside, after = raw[:match.start()], match.group(1), raw[match.end():]
    options = {before + after, before + inside + after}
    if before:
        options.add(before[:-1] + inside + after)  # 앞 글자 바꿈
    return {name for option in options for name in _name_variants(option)}


def herbal_names(chunks: Iterable[dict]) -> dict[str, str]:
    """색인 청크의 '한약의 처방명 및 이와 유사명칭' 표 → {이름(공백 제거): 표 행 청크 ID}."""
    chunks = list(chunks)
    # 제목이 든 청크(표 전체 …:B001 또는 첫 행 …:B001:R001)로 표 ID를 찾고, 그 표의 행 청크(…:B001:R003)만
    # 읽는다. 운영 색인(noparent)에는 표 전체 청크가 없다. 같은 고시의 다른 표는 뺀다.
    tables = tuple(f"{_ROW_SUFFIX.sub('', c['chunk_id'])}:" for c in chunks
                   if c.get("chunk_type") == "table" and c.get("chunk_id")
                   and _HERBAL_TITLE in (c.get("text") or "") and "유사명칭" in (c.get("text") or ""))
    names: dict[str, str] = {}
    for chunk in chunks:
        chunk_id = chunk.get("chunk_id") or ""
        if not tables or not chunk_id.startswith(tables):
            continue
        cells = [re.sub(r"\s+", "", cell) for cell in _CELL.findall(chunk.get("text") or "")]
        if len(cells) < 2 or cells[0] in ("한약처방명",):
            continue
        raw_names = [cells[0]] + [part for cell in cells[1:] for part in cell.split(",")]
        for raw in raw_names:
            if raw in _SKIP:
                continue
            for name in _name_variants(raw):
                if len(name) >= 3 and name not in _SKIP:
                    names.setdefault(name, chunk_id)
    return names


def herbal_match(text: str, names: dict[str, str]) -> str | None:
    """광고 문구에 나온 한약 처방명(또는 유사명칭)의 표 행 청크 ID. 가장 긴 이름 우선."""
    if not names:
        return None
    for name in sorted(names, key=len, reverse=True):
        for match in re.finditer(re.escape(name), text):
            if _AFTER_NAME.match(text, match.end()):
                return names[name]
    return None


def medical_queries_v16(text: str, category: str, queries: list[LegalQuery], herbal: dict[str, str] | None = None,
                        limit: int = 3) -> list[LegalQuery]:
    """새 규칙이 켜지면 기존 가설 앞에 둔다. 켜진 새 규칙이 없으면 기존 가설 그대로."""
    compact = re.sub(r"\s+", "", text)
    added = []
    if herbal_match(text, herbal or {}):
        added.append(LegalQuery(*HERBAL_RULE))
    fired = {name for name, pattern, _ in _RULES if _affirmed(name, pattern, compact)}
    for name, _, query in _RULES:
        if name in fired and _SAME_ITEM.get(name) not in fired:
            added.append(LegalQuery(name, query))
    if hff_term_claim(text, category):
        added.append(LegalQuery(*HFF_TERM_RULE))
    if not added:
        return queries
    replaced = {_REPLACES[q.rule] for q in added if q.rule in _REPLACES}
    rest = [q for q in queries if q.rule not in replaced]
    return (added + rest)[:limit]
