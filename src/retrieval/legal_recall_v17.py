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
  - factual_content 자리 제한  다른 가설 뒤로 보내고, 좁은 가설 상위는 2개(4호 가목·다목)만 예약 후보로 둔다.
질의 문장은 별표 1 해당 목 문장에서 만들었다. 정답·청크 ID는 쓰지 않는다.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from src.retrieval.legal_candidate_guard import ANNEX1_R012, clause_applicable, functional_claim_signal
from src.retrieval.legal_query_expansion import LegalQuery
from src.retrieval.legal_recall_v16 import NARROW_RULES as V16_NARROW_RULES, _RULES as V16_RULES, HERBAL_RULE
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
NARROW_RULES = V16_NARROW_RULES | {GENERAL_FUNCTIONAL_RULE[0], UNRECOGNIZED_FUNCTION_RULE[0]}
# 좁은 가설 상위 몇 개를 예약 후보로 둘지. 적지 않은 가설은 3개 (v8~v16과 같음).
HEAD_COUNTS = {FACTUAL_RULE: 2}


def queries_v17(text: str, category: str, queries: list[LegalQuery], *, nutrient_claim: bool,
                recognized: Iterable[str] = (), limit: int = 3) -> list[LegalQuery]:
    """v16까지의 가설 목록(상한 없이 받은 것)에 v17 가설을 넣고 숫자 가설을 뒤로 보낸 뒤 3개로 자른다."""
    added = []
    if category == "HEALTH_FUNCTIONAL_FOOD" and unrecognized_topics(text, recognized):
        added.append(LegalQuery(*UNRECOGNIZED_FUNCTION_RULE))
    if not nutrient_claim and functional_claim_signal_v17(text, category) and _affirmed_function(text):
        added.append(LegalQuery(*GENERAL_FUNCTIONAL_RULE))
    replaced = set().union(*(_REPLACES.get(q.rule, set()) for q in added)) if added else set()
    kept = [q for q in queries if q.rule not in replaced]
    # v16 순서는 그대로 두고(숫자 가설 자리도 그대로), 새 가설은 앞쪽 질병·의약품 가설 바로 뒤에 끼운다.
    at = next((i for i, q in enumerate(kept) if q.rule not in _MEDICAL_FIRST), len(kept))
    return (kept[:at] + added + kept[at:])[:limit]


def _affirmed_function(text: str) -> bool:
    """효능 서술 바로 뒤의 부정('개선하지 않습니다', '도움을 주지 않아요')은 고지 문장이라 켜지 않는다."""
    compact = re.sub(r"\s+", "", text or "")
    return any(not _NEGATED_AFTER.match(compact, match.end()) for match in _PREDICATE.finditer(compact))


def narrow_query_heads_v17(rankings: dict[str, list], fused: list, narrow) -> list:
    """`narrow_query_heads`와 같되 가설마다 HEAD_COUNTS만큼만 앞에 둔다."""
    heads = [hit for name, hits in rankings.items() if name in narrow
             for hit in hits[:HEAD_COUNTS.get(name, 3)]]
    seen = set()
    return [hit for hit in heads + fused if not (hit.chunk_id in seen or seen.add(hit.chunk_id))]


def narrow_head_ids_v17(rankings: dict[str, list], narrow) -> set[str]:
    return {hit.chunk_id for name, hits in rankings.items() if name in narrow
            for hit in hits[:HEAD_COUNTS.get(name, 3)]}
