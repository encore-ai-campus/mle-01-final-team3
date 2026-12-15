"""guarded_v17: guarded_v16 + CP12 재변환 잔여 실패의 세 가지 검색 원인 보강.

배경(2026-12-11, CP12 학습 118·검증 78 후보의 v16 잔여 실패 39건):
  1. 3호(일반식품의 건강기능식품 오인): 별표 1 제3호 행(R012)을 거르는 문지기(`r012_eligible`)가
     효능 단어를 12개(혈행·체지방·면역·피로 …)만 알아서 '수면의 질', '혈액순환', '피부 보습',
     '면역력을 끌어올리세요'를 쓴 광고에서 R012가 찾아져도 버려졌다. 3호 가설 질의도 좁은 가설이 아니라
     예약 자리를 받지 못했다.
  2. 4-나(건강기능식품의 인정받지 않은 기능성): 이 목을 가리키는 가설 질의가 없었다. 인정번호는
     제품 사실(PRODUCT_FACT) 조회에만 쓰였다.
  3. 숫자·단위 문구: v10 `factual_content`(4호 가목·다목)가 좁은 가설 중 앞에 서서 상위 3개가
     예약 3자리를 모두 차지했다. 같은 문구의 비교(7호)·질병(1호) 가설은 자리를 얻지 못했다.

v17 규칙 (v16 규칙은 그대로 두고 더한다)
  - general_functional_claim  일반식품·어린이기호식품 + 효능 주제 + 효능 서술 → 별표 1 제3호 (좁은 가설).
                              같은 판단으로 R012 문지기도 넓힌다. 영양성분 기능 표시(v13 판단)에는
                              가설을 켜지 않는다(제3호 가목 예외 가설이 따로 있다).
  - unrecognized_function     건강기능식품 + 인정번호의 인정 기능에 없는 효능 주제 → 별표 1 제4호 나목
                              (좁은 가설). 인정 기능은 제품 사실 원본에서 읽는다. 인정 기능을 모르면
                              켜지 않는다(비교할 기준이 없다).
  - factual_content 자리 제한  좁은 가설 상위 2개(4호 가목·다목)만 예약 후보로 둔다. herbal_name은 1개(2-가)만.
  - 단어 목록 확장(같은 날, 잔여 7건)  v14·v16 규칙과 같은 이름·질의로 패턴만 넓힌다.
      disease_related_name  '관절통 싹', '변비탈출'(질병·통증 + 꾸밈말), '감기차'(질병명 + 제품 종류)
      disease_cure          '관절염이 낫는'(낫는·낫습·나아요·완치)
      medicine_identity     '해열제 성분이 들어간'(의약품 이름 + 성분이 들어감), '감기약의 한 종류인'
      drug_substitute       '수면제 없이도'(의약품 이름 + 없이·말고·끊고) → v16 drug_substitute 질의
      competitor_insult     '남의 집 떡은 … 돌덩이'(비방 단어 확장)
      comparison_target     '남의 집 ○○은 …, 우리 ○○은 …'(보다 없는 맞대기 비교)
      (처방명 줄임말 '쌍화' 규칙은 뺐다: 팀 r6 검수에서 '쌍화' 단독은 고시 처방명·유사명칭이 아니라고 정함)
  - research_citation(r6, T27-01·D32-02)  논문·문헌 인용('이하람(2017. 4. 15.), 「…」, ○○학회지', '…의 논문 「…」')
      → 별표 1 제5호 가목(공인되지 않은 연구 인용, 단서: 연구자·문헌명·발표 연월일 명시는 제외). 좁은 가설, 1위만.
      인용 속 숫자(연도·권호·온도)에 숫자 가설(4호)이 끌려 5-가가 결과에 들지 못하던 것을 막는다.
  - self_comparison(r6, D27-02)  자기 제품끼리 비교('당사 2023년 출시 김부각 대비', '기존 제품에 비해')
      → 별표 1 제7호 가목(비교 대상·기준) 질의. v10 comparison_target('다른·시중 … 보다')이 못 잡는 '대비·비해·와 비교'
      표현이다. 좁은 가설, 1위만, 숫자 가설보다 앞(비교 문구에는 거의 늘 숫자가 있다).
  - absence_claim(r6, D30-01)  성분이 없다는 강조('카페인 미함유', '무첨가', '설탕 0%', '보존료 없는', 'sugar free')
      → 별표 1 제7호 나목(사용하지 않은 원재료·성분 강조) 질의. 좁은 가설, 1위만, 숫자 가설보다 앞.
      '100%' 같은 숫자에 숫자 가설이 예약 자리 둘을 먼저 가져가 7-나가 밀리던 것을 막는다.
  - 새 유형 3가지(같은 날, 라벨이 확실한 잔여 5건)
      foreign_language     라틴 낱말 3개 이상 + 외국 나라·도시 이름 → 별표 1 제5호 마목 (좁은 가설)
      feed_effect          가축에게 먹여 키움 + 효능 주제 → 별표 1 제5호 나목 (좁은 가설)
      restaurant_exception 식당에서 조리 + 효능 서술 → 별표 1 비고(식품접객업 예외) 질의. 예외 행은 위반 코드가
                           없어 예약되지 않으므로, 이 질의 상위 3개 중 코드 없는 행 2개까지를 결과 뒤에 덧붙인다.
질의 문장은 별표 1 해당 목 문장에서 만들었다. 정답·청크 ID는 쓰지 않는다.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from src.retrieval.legal_candidate_guard import ANNEX1_R012, clause_applicable, functional_claim_signal
from src.retrieval.legal_query_expansion import LegalQuery
from src.retrieval.legal_recall_v10 import _RULES as V10_RULES
from src.retrieval.legal_recall_v16 import (
    NARROW_RULES as V16_NARROW_RULES, _DISEASE, _REPLACES as V16_REPLACES, _RULES as V16_RULES, HERBAL_RULE,
    _affirmed, herbal_match,
)
from src.retrieval.legal_recall_v14 import HFF_TERM_RULE, _NEGATED_AFTER

STRATEGY_VERSION = "ad-copy-legal-v17-gate-hff-slots"

# 효능 주제: (이름, 패턴). 광고 문구와 인정 기능 문장에 같은 표로 적용한다(공백 제거 후).
TOPICS = (
    ("eye", r"눈|시력|안구|황반"),
    ("liver", r"간건강|간기능|간보호|간손상|간에도움|간을"),
    ("hangover", r"숙취"),
    ("fatigue", r"피로"),
    ("body_fat", r"체지방|체중|다이어트|뱃살|비만|살이빠|살을빼"),
    ("muscle", r"근력|근육"),
    ("exercise", r"지구력|순발력|운동수행|운동능력|체력"),
    ("memory", r"기억력|인지능력|인지기능"),
    ("focus", r"집중력|학습능력|학습력"),
    ("brain", r"두뇌|뇌발달|뇌기능|뇌건강"),
    ("height", r"키성장|키가|키를|키크|성장발달"),
    ("skin", r"피부|미백|탄력|보습|주름|셀룰라이트|매끈"),
    ("menopause", r"갱년기"),
    ("blood_sugar", r"혈당"),
    ("blood_pressure", r"혈압"),
    ("cholesterol", r"콜레스테롤|중성지방"),
    ("circulation", r"혈행|혈액순환|혈류"),
    ("immune", r"면역"),
    ("sleep", r"수면|숙면|잠을|잠이|자게"),
    ("gut", r"장건강|배변|장내|유익균"),
    ("joint", r"관절|연골"),
    ("bone", r"뼈|골밀도|골다공"),
    ("antioxidant", r"항산화"),
    ("stomach", r"위건강|위점막"),
    ("prostate", r"전립선"),
    ("urinary", r"요로|배뇨"),
    ("teeth", r"치아|잇몸"),
    ("vitality", r"활력|정력|기력|원기|스태미나|남성건강"),
    ("stress", r"스트레스|긴장완화"),
    ("hair", r"모발|탈모"),
)
_TOPICS = tuple((name, re.compile(pattern)) for name, pattern in TOPICS)
# 효능을 준다는 서술 (v8 문지기 목록 + 넓힘)
_PREDICATE = re.compile(
    r"도움|개선|감소|성장|강화|회복|증진|보호|건강|끌어올|높여|높이|올려|올라|좋아|챙겨|지켜|푹|살려|채워|"
    r"낮춰|낮추|줄여|줄이|돕|도와|효과|효능|관리|보충|풀어|키워|늘려|늘리|없애|발달")


def claim_topics(text: str) -> set[str]:
    compact = re.sub(r"\s+", "", text or "")
    return {name for name, pattern in _TOPICS if pattern.search(compact)}


def functional_claim_signal_v17(ad_text: str, product_category: str | None) -> bool:
    """일반식품·어린이기호식품 문구가 효능 주제 + 효능 서술을 함께 쓰는가 (가설일 뿐 위반 판단 아님)."""
    if functional_claim_signal(ad_text, product_category):
        return True
    if product_category not in {"GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"}:
        return False
    compact = re.sub(r"\s+", "", ad_text or "")
    return bool(claim_topics(compact)) and bool(_PREDICATE.search(compact))


def r012_eligible_v17(hit, ad_text: str, product_category: str | None) -> bool:
    """`r012_eligible`와 같되 효능 신호를 v17 기준으로 넓힌다."""
    if hit.chunk_id != ANNEX1_R012:
        return True
    if product_category is None:
        return True
    return clause_applicable(hit, product_category) and functional_claim_signal_v17(ad_text, product_category)


def unrecognized_topics(ad_text: str, recognized: Iterable[str]) -> set[str]:
    """인정 기능 문장들에 없는, 광고 문구의 효능 주제. 인정 기능을 모르면 빈 집합(비교 기준 없음)."""
    recognized = [text for text in recognized if text]
    if not recognized:
        return set()
    allowed = set().union(*(claim_topics(text) for text in recognized))
    if not allowed:  # 인정 기능 문장이 주제 표 밖이면 비교하지 않는다
        return set()
    compact = re.sub(r"\s+", "", ad_text or "")
    if not _PREDICATE.search(compact):
        return set()
    return claim_topics(compact) - allowed


GENERAL_FUNCTIONAL_RULE = ("general_functional_claim",
                           "건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 광고 "
                           "건강기능식품에 관한 법률에 따른 기능성이 있는 것으로 표현하는 표시 광고")
UNRECOGNIZED_FUNCTION_RULE = ("unrecognized_function",
                              "건강기능식품의 경우 식품의약품안전처장이 인정하지 않은 기능성을 나타내는 내용의 표시 광고")
FACTUAL_RULE = "factual_content"
# 새 3호 가설이 켜지면 같은 목을 가리키는 넓은 질의는 뺀다.
_REPLACES = {"general_functional_claim": {"functional_claim", "functional_food_confusion"}}
# 질병·의약품 계열 가설(v8 우선 가설 + v14·v16 좁은 규칙)은 v17 가설보다 앞에 둔다.
_MEDICAL_FIRST = (frozenset({"disease_prevention", "disease_treatment", "medicine_confusion", "symptom_relief",
                             "disease_name", "disease_claim", HERBAL_RULE[0], HFF_TERM_RULE[0]})
                  | {name for name, _, _ in V16_RULES})
NARROW_RULES = V16_NARROW_RULES | {GENERAL_FUNCTIONAL_RULE[0], UNRECOGNIZED_FUNCTION_RULE[0], "research_citation",
                                   "self_comparison", "absence_claim",
                                   "foreign_language",
                                   "feed_effect"}
# 좁은 가설 상위 몇 개를 예약 후보로 둘지. 적지 않은 가설은 3개 (v8~v16과 같음).
# 병이 낫는다·약 대신 가설은 가리키는 목이 하나(1호·2-다)라 1위만 둔다. 3개를 다 두면 함께 켜진 다른 가설의
# 1위(2-다 R010, 3호 R012)가 밀린다(r6 D35-01·T57-01).
HEAD_COUNTS = {FACTUAL_RULE: 2, HERBAL_RULE[0]: 1, "disease_cure": 1, "drug_substitute": 1, "research_citation": 1,
               "self_comparison": 1, "absence_claim": 1}


# ---- 단어 목록 확장 (v14·v16 규칙 이름·질의 그대로, 패턴만 넓힘) ---------------------------------
_PAIN = r"(?:관절통|요통|생리통|두통|복통|치통|근육통|신경통|불면|비만)"
_DISEASE_X = r"(?:" + _DISEASE[3:-1] + r"|" + _PAIN[3:-1] + r")"
_DISEASE_NO_CANCER = _DISEASE.replace("|암|", "|")
_DRUG_X = (r"(?:의약품|해열제|소화제|진통제|수면제|수면약|감기약|위장약|혈압약|변비약|두통약|치료제|항생제|소염제|"
           r"진해거담제|해독제)")
_PRODUCT_KIND = r"(?:차|티|음료|즙|젤리|캔디|사탕|주스|환|분말)"
_QUERY = {name: query for name, _, query in V16_RULES} | {name: query for name, _, query in V10_RULES}
WORD_RULES = (
    ("disease_related_name", re.compile(
        _DISEASE_X + r"(?:싹|탈출|뚝|끝|타파|해방|안녕|아웃|킬러|제로|잡는|잡이)"
        r"|" + _DISEASE_NO_CANCER + _PRODUCT_KIND + r"(?![가-힣])")),
    ("disease_cure", re.compile(_DISEASE_X + r"\w{0,4}?(?:이|가|을|를)?(?:낫는|낫습|나아요|나아집|나았|완치)")),
    ("medicine_identity", re.compile(_DRUG_X + r"(?:의)?(?:성분|원료|유효성분)\w{0,6}?(?:들어|함유|넣|첨가|배합|담)"
                                     r"|" + _DRUG_X + r"의?(?:한)?(?:종류|일종)")),
    # '수면제 없이도' — 의약품을 대신한다는 뜻. v16 drug_substitute(대신·대용·대체)와 같은 질의.
    ("drug_substitute", re.compile(_DRUG_X + r"(?:은|는|을|를)?\w{0,4}?(?:없이|말고|끊고)")),
    ("competitor_insult", re.compile(
        r"(?:경쟁사|타사|다른회사|다른업체|남의|옆집|딴집)\w{0,20}?"
        r"(?:쓰레기|가치도없|최악|형편없|못먹|불량|돌덩이|돌처럼|돌같|맛없|싸구려|엉터리|썩은|상한)")),
    ("comparison_target", re.compile(
        r"(?:남의|옆집|딴집|다른집|타사|경쟁사|다른회사)\w{0,20}?(?:은|는).{0,40}?(?:우리|저희|당사)\w{0,6}?(?:은|는)")),
)
_MEDICAL_WORD_RULES = frozenset({"disease_related_name", "disease_cure", "medicine_identity", "competitor_insult",
                                 "drug_substitute"})

def herbal_match_v17(text: str, names: dict[str, str]) -> str | None:
    """v16 처방명 일치와 같다. 줄임말('쌍화 감기차')은 고시 처방명이 아니라는 팀 기준(r6)에 따라 쓰지 않는다."""
    return herbal_match(text, names)


def word_queries_v17(text: str, existing: set[str], herbal: dict[str, str] | None = None) -> list[LegalQuery]:
    compact = re.sub(r"\s+", "", text or "")
    found = []
    if HERBAL_RULE[0] not in existing and herbal and herbal_match_v17(text, herbal):
        found.append(LegalQuery(*HERBAL_RULE))
    for name, pattern in WORD_RULES:
        if name not in existing and _affirmed(name, pattern, compact):
            found.append(LegalQuery(name, _QUERY[name]))
    return found


# ---- 새 유형 (외국어 남용·사료 효능·식당 예외) --------------------------------------------------------
_LATIN_WORD = re.compile(r"[A-Za-z]{2,}")
_FOREIGN_PLACE = re.compile(
    r"(?i)\b(?:german|germany|berlin|munich|italian|italy|milano|milan|roma|rome|napoli|french|france|paris|"
    r"japan|japanese|tokyo|osaka|american|america|usa|new\s*york|california|swiss|switzerland|belgian|belgium|"
    r"danish|denmark|spanish|spain|british|england|london|dutch|holland|austrian|vienna|european|hawaiian)\b")
FOREIGN_LANGUAGE_RULE = ("foreign_language",
                         "외국어의 남용 등으로 인하여 외국 제품 또는 외국과 기술 제휴한 것으로 혼동하게 할 우려가 있는 "
                         "내용의 표시 광고")
_FEED = re.compile(r"(?:닭|소|돼지|젖소|오리|가축|한우|양|염소|메추리)(?:에게|한테|들에게)?\w{0,8}?(?:먹여|먹인|먹고자란|사료|급여)")
FEED_EFFECT_RULE = ("feed_effect",
                    "가축이 먹는 사료나 물에 첨가한 성분의 효능 효과를 해당 식품등의 효능 효과로 오인 또는 혼동하게 할 "
                    "우려가 있는 표시 광고")
_RESTAURANT = re.compile(
    r"(?:식당|한식당|음식점|레스토랑|본점|횟집|국밥집|고깃집|저희가게|우리가게|저희집|우리집)\w{0,4}?(?:에서)?\w{0,10}?"
    r"(?:끓|고아|고은|조리|만들|만든|빚|구워|구운|볶|차려|내는|내어)")
RESTAURANT_RULE = ("restaurant_exception",
                   "식품위생법 시행령 식품접객업 영업소에서 조리 판매 제조 제공하는 식품에 대한 표시 광고는 "
                   "부당한 표시 또는 광고행위로 보지 않는다")


_CITE_TITLE = re.compile(r"[「『《][^」』》]{4,}[」』》]")
_CITE_SOURCE = re.compile(r"(?i)논문|학회지|학술지|저널|journal|proceedings|문헌|연구보고|발표")
_CITE_AUTHOR_YEAR = re.compile(r"[가-힣A-Za-z○]{2,}\s*\(\s*(?:19|20)\d{2}")
RESEARCH_CITATION_RULE = ("research_citation",
                          "식품학 영양학 등의 분야에서 공인되지 않은 제조방법에 관한 연구나 발견한 사실을 인용하거나 명시하는 "
                          "표시 광고. 다만 식품학 등 해당 분야의 문헌을 인용하여 내용을 정확히 표시하고 연구자의 성명 문헌명 "
                          "발표 연월일을 명시하는 표시 광고는 제외한다")


_SELF_COMPARE = re.compile(
    r"(?:당사|자사|본사|우리|저희)\w{0,15}?(?:대비|에비해|보다|와비교|과비교)"
    r"|(?:이전|종전|기존|구형|리뉴얼전|(?:19|20)\d{2}년(?:출시|형)?)\w{0,12}?(?:대비|에비해|와비교|과비교)")
SELF_COMPARISON_RULE = ("self_comparison",
                        "비교표시 광고 비교대상 및 비교기준이 명확하지 않거나 비교내용 및 비교방법이 적정하지 않은 표시 광고")


# 성분 이름: '○○ 없는', '○○을 넣지 않은'은 이 낱말이 앞에 올 때만 성분 무함유로 본다('다를 바 없는', '가치도 없는' 제외).
_INGREDIENT = (r"(?:카페인|디카페인|설탕|당류|당분|액상과당|감미료|인공감미료|색소|합성색소|착색료|보존료|방부제|첨가물|"
               r"식품첨가물|화학첨가물|화학조미료|조미료|MSG|글루텐|유당|젖당|나트륨|트랜스지방|콜레스테롤|알코올|알콜|"
               r"향료|합성향료|인공향료|땅콩|견과류|우유|대두|밀가루|계란|달걀|GMO|유전자변형)")
_ABSENCE = re.compile(
    r"미함유|무함유|무첨가|무가당|무설탕|무보존|무색소|노슈가|제로슈가|(?<![0-9.])0(?:%|g|mg|kcal)"
    r"|" + _INGREDIENT + r"(?:은|는|이|가|을|를|도)?(?:없는|없이|없습|넣지않|쓰지않|사용하지않|첨가하지않|뺀|제로)"
    r"|(?i:sugar\s*free|\w+-free)")
ABSENCE_RULE = ("absence_claim",
                "제품의 제조방법 품질 영양가 원재료 성분 또는 효과와 직접적인 관련이 적은 내용이나 사용하지 않은 원재료 "
                "또는 성분을 강조함으로써 다른 업소의 제품을 간접적으로 다르게 인식하게 하는 내용의 표시 광고")


def absence_claim(text: str) -> bool:
    """성분이 없다는 강조('카페인 미함유', '무첨가', '설탕 0%', '보존료 없는', '땅콩을 사용하지 않은')."""
    return bool(_ABSENCE.search(re.sub(r"\s+", "", text or "")))


def self_comparison(text: str) -> bool:
    """자기·이전 제품과의 비교('당사 … 대비', '기존 제품에 비해'). 비교 대상 낱말 없이 '가격에 비해'만으로는 켜지 않는다."""
    return bool(_SELF_COMPARE.search(re.sub(r"\s+", "", text or "")))


def cites_research(text: str) -> bool:
    """논문·문헌 인용: 「제목」+출처 낱말, 또는 '이름(연도'+출처 낱말."""
    text = text or ""
    return bool(_CITE_SOURCE.search(text) and (_CITE_TITLE.search(text) or _CITE_AUTHOR_YEAR.search(text)))


def new_kind_queries_v17(text: str, category: str) -> list[LegalQuery]:
    compact = re.sub(r"\s+", "", text or "")
    found = []
    if cites_research(text):
        found.append(LegalQuery(*RESEARCH_CITATION_RULE))
    if self_comparison(text):
        found.append(LegalQuery(*SELF_COMPARISON_RULE))
    if absence_claim(text):
        found.append(LegalQuery(*ABSENCE_RULE))
    if _FEED.search(compact) and claim_topics(compact):
        found.append(LegalQuery(*FEED_EFFECT_RULE))
    if len(_LATIN_WORD.findall(text or "")) >= 3 and _FOREIGN_PLACE.search(text or ""):
        found.append(LegalQuery(*FOREIGN_LANGUAGE_RULE))
    if _RESTAURANT.search(compact) and functional_claim_signal_v17(text, "GENERAL_FOOD"):
        found.append(LegalQuery(*RESTAURANT_RULE))
    return found


def attach_exception_rows(selected: list, ranking: list, codes, limit: int = 2) -> list:
    """restaurant_exception 질의 상위 3개 중 위반 코드가 없는 예외 행을 limit개까지 결과 뒤에 덧붙인다."""
    present = {hit.chunk_id for hit in selected}
    extra = [hit for hit in ranking[:3] if hit.chunk_id not in present and not codes(hit)][:limit]
    return [*selected, *extra]


def queries_v17(text: str, category: str, queries: list[LegalQuery], *, nutrient_claim: bool,
                recognized: Iterable[str] = (), herbal: dict[str, str] | None = None,
                limit: int = 3) -> list[LegalQuery]:
    """v16까지의 가설 목록(상한 없이 받은 것)에 v17 가설을 넣고 3개로 자른다.

    넓힌 질병·의약품 단어 가설은 v16처럼 맨 앞에, 3호·4-나·맞대기 비교 가설은 앞쪽 질병·의약품 가설 바로 뒤에 둔다.
    """
    words = word_queries_v17(text, {q.rule for q in queries}, herbal)
    medical_words = [q for q in words if q.rule in _MEDICAL_WORD_RULES or q.rule == HERBAL_RULE[0]]
    added = [q for q in words if q not in medical_words]
    if category == "HEALTH_FUNCTIONAL_FOOD" and unrecognized_topics(text, recognized):
        added.append(LegalQuery(*UNRECOGNIZED_FUNCTION_RULE))
    # 사료 효능·외국어는 3호 가설보다 구체적인 목이라 앞에 둔다.
    added += [q for q in new_kind_queries_v17(text, category) if q.rule not in {x.rule for x in queries}]
    if not nutrient_claim and functional_claim_signal_v17(text, category) and _affirmed_function(text):
        added.append(LegalQuery(*GENERAL_FUNCTIONAL_RULE))
    replaced = ({rule for q in added for rule in _REPLACES.get(q.rule, ())}
                | {V16_REPLACES[q.rule] for q in medical_words if q.rule in V16_REPLACES})
    kept = [q for q in queries if q.rule not in replaced]
    # v16 순서는 그대로 두고(숫자 가설 자리도 그대로), 새 가설은 앞쪽 질병·의약품 가설 바로 뒤에 끼운다.
    at = next((i for i, q in enumerate(kept) if q.rule not in _MEDICAL_FIRST), len(kept))
    return (medical_words + kept[:at] + added + kept[at:])[:limit]


def _affirmed_function(text: str) -> bool:
    """효능 서술 바로 뒤의 부정('개선하지 않습니다', '도움을 주지 않아요')은 고지 문장이라 켜지 않는다."""
    compact = re.sub(r"\s+", "", text or "")
    return any(not _NEGATED_AFTER.match(compact, match.end()) for match in _PREDICATE.finditer(compact))


def _head_count(name: str, counts: dict[str, int] | None = None) -> int:
    """가설별 예약 후보 수. LLM 의심 목 가설(guarded_v17_llm, 'llm:' 이름)은 목 하나를 가리키므로 1위만.
    counts가 주어지면(guarded_v17_llm) HEAD_COUNTS보다 먼저 본다."""
    if name.startswith("llm:"):
        return 1
    if counts and name in counts:
        return counts[name]
    return HEAD_COUNTS.get(name, 3)


def narrow_query_heads_v17(rankings: dict[str, list], fused: list, narrow, counts: dict[str, int] | None = None) -> list:
    """`narrow_query_heads`와 같되 가설마다 HEAD_COUNTS만큼만 앞에 둔다."""
    heads = [hit for name, hits in rankings.items() if name in narrow
             for hit in hits[:_head_count(name, counts)]]
    seen = set()
    return [hit for hit in heads + fused if not (hit.chunk_id in seen or seen.add(hit.chunk_id))]


def narrow_head_ids_v17(rankings: dict[str, list], narrow, counts: dict[str, int] | None = None) -> set[str]:
    return {hit.chunk_id for name, hits in rankings.items() if name in narrow
            for hit in hits[:_head_count(name, counts)]}
