"""복합 광고 문구를 표현·성분·효능 세 부분으로 나눈다 (규칙, LLM 없음).

  성분: 사전(제품 정보 원료 + 그래프 Ingredient 이름)에 있는 낱말. 긴 것부터, 겹치지 않게.
  효능: 몸·건강 주제어 + 효과 서술이 붙은 구절, 그리고 4-라·제3호 규칙(legal_llm_fallback)이 쓰는 몸속 변화 구절.
  표현: 단정·과장·강조 표지(100%, 싹, 한 번에, 걱정 없이 …)와, 성분·효능을 뺀 나머지 문장.

나눈 결과는 판정이 아니다. 2·3·5홉 비교 표에서 질의가 어떤 부분으로 이루어졌는지 보여 주는 용도다.
규칙이 못 잡은 문구(세 부분 중 효능이 비는 경우 등)는 method="rule"과 함께 빈 목록으로 남겨, 나중에
LLM 분해로 채울지 판단한다.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
from typing import Iterable

from src.retrieval.legal_llm_fallback import _BODY_CHANGE, _BODY_EFFECT

DECOMPOSITION_VERSION = "query-decomposition-rule-v2"

# 몸·건강 주제어와 흔한 증상어. 효능 구절을 찾는 데만 쓰고, 1호(질병) 여부는 판단하지 않는다.
# 한 글자 주제어('간', '장', '위' …)는 낱말 첫머리일 때만 맞춘다('포장', '시장', '대용량'에 걸리지 않게).
_TOPIC = (r"(?:면역력?|피로|활력|기운|관절|연골|치아|피부|탄력|주름|보습|혈관|혈액순환|혈행|혈당|혈압|콜레스테롤|"
          r"중성지방|장건강|배변|소화|시력|기억력|인지|두뇌|집중력|수면|숙면|스트레스|긴장|체지방|체중|"
          r"뱃살|붓기|부기|노폐물|독소|근력|근육|성장|모발|머리카락|탈모|갱년기|전립선|기관지|호흡기|감기|"
          r"컨디션|숙취|해독|디톡스|신진대사|칼슘흡수|에너지|"
          r"속쓰림|위염|침침|뻑뻑|불편함?|염증|통증|변비|설사|숙변|비염|기침|가래|"
          r"(?<![가-힣])(?:뼈|간|장|위|눈|키|목|속|몸))")
_EFFECT = (r"(?:도움|도와|돕|좋아|좋은|좋게|건강|튼튼|든든|개선|강화|높여|높이|낮춰|낮추|지켜|지키|챙기|챙겨|"
           r"회복|활성|증진|유지|보호|관리|케어|풀어|풀려|해소|줄여|줄이|막아|없이|걱정|살아|되살|채워|채우|"
           r"태우|태워|분해|배출|빼|빠지|제거|녹여|없애|청소|씻어|날려|쏙|쫙|"
           r"낫|나아|치료|예방|완화|덜어|덜|줄어|가라앉|편안|편하|사라|풀리|올라|올려|쑥쑥|책임|내보내|흡착|힘을\s?잃)")
_JOSA = r"(?:을|를|이|가|은|는|도|에|의|까지|만|과|와)?"
# 주제어와 효과 서술 사이는 같은 마디 안(쉼표·마침표 없이) 12자까지 허용한다: '면역력은 이 꿀 한 스푼으로 챙기세요'
_EFFECT_PHRASE = re.compile(_TOPIC + _JOSA + r"[^,.!?]{0,12}?" + _EFFECT + r"[^\s,.!?]*")

# 단정·과장·강조 표지
_EXPRESSION_MARKERS = re.compile(
    r"100\s?%|백\s?퍼센트|싹|쏙|쫙|확\b|한\s?번에|단숨에|단번에|즉시|바로|금세|순식간에|완벽|확실|"
    r"걱정\s?없|고민\s?끝|끝판왕|최고|최강|유일|기적|놀라운|특효|만능|오직|만으로|하나로|한\s?잔이면|한\s?알로|"
    r"매일|하루\s?한|평생|영원|무조건|절대|반드시|누구나|모두|확\s?달라|달라진|효과\s?만점|"
    r"인정받은|인증받은|특허|임상|공식|말끔히|깨끗이|가볍게|두\s?배|하나면|대신")


@dataclass(frozen=True)
class Decomposition:
    text: str
    ingredients: list[str] = field(default_factory=list)
    effects: list[str] = field(default_factory=list)
    expressions: list[str] = field(default_factory=list)
    residual: str = ""
    method: str = "rule"
    version: str = DECOMPOSITION_VERSION

    def parts_found(self) -> list[str]:
        return [name for name, value in (("성분", self.ingredients), ("효능", self.effects),
                                         ("표현", self.expressions)) if value]

    def to_dict(self) -> dict:
        return asdict(self)


def _clean_name(name: str) -> str:
    """'대두(미국산 70%, 국산 30%)' → '대두'. 괄호 설명과 앞뒤 공백을 뺀다."""
    return re.sub(r"\s*[(\[].*?[)\]]\s*", "", str(name or "")).strip()


def ingredient_lexicon(*sources: Iterable[str]) -> list[str]:
    """원료 이름 목록을 합쳐 두 글자 이상만 남기고, 긴 것부터 정렬한다(긴 이름을 먼저 맞추기 위해)."""
    names = {_clean_name(n) for source in sources for n in (source or [])}
    return sorted((n for n in names if len(n) >= 2), key=lambda n: (-len(n), n))


def sub_queries(d: "Decomposition", min_chars: int = 4) -> list[tuple[str, str]]:
    """분해 결과 → 따로 검색할 부분 질의 [(부분, 질의)].

    효능 구절은 하나씩. 표현은 표지 낱말('싹', '100%')만으로는 검색이 안 되므로, 표지가 있을 때 성분·효능을 뺀
    나머지 문장(residual)을 표현 질의로 쓴다. 성분 이름만으로는 법령 조항을 찾기 어려워 법령 검색에는 쓰지 않는다
    (성분은 그래프 성분→기능성 경로로 본다). 원문과 같거나 너무 짧은 질의는 뺀다.
    """
    out, seen = [], {d.text.strip()}
    candidates = [("효능", e) for e in d.effects]
    if d.expressions and d.residual:
        candidates.append(("표현", d.residual))
    for part, query in candidates:
        query = query.strip()
        if len(query) >= min_chars and query not in seen:
            seen.add(query)
            out.append((part, query))
    return out


def merge_rankings(rankings: list[list[str]], k: int = 60) -> list[str]:
    """순위 목록 여러 개를 RRF(순위 역수 합)로 합친다. 첫 목록(원문 질의)이 동점에서 앞선다."""
    score: dict[str, float] = {}
    first_seen: dict[str, tuple[int, int]] = {}
    for li, ranking in enumerate(rankings):
        for rank, cid in enumerate(dict.fromkeys(ranking), 1):
            score[cid] = score.get(cid, 0.0) + 1.0 / (k + rank)
            first_seen.setdefault(cid, (li, rank))
    return sorted(score, key=lambda cid: (-score[cid], first_seen[cid]))


def product_lexicon(ingredients: Iterable[str]) -> list[str]:
    """제품 정보 원료는 그 제품의 원료라 한 글자('콩', '꿀')도 쓴다. 그래프 사전에는 쓰지 않는다('배'·'간' 오탐)."""
    names = {_clean_name(n) for n in (ingredients or [])}
    return sorted((n for n in names if n), key=lambda n: (-len(n), n))


def _take(text: str, spans: list[tuple[int, int]], start: int, end: int) -> bool:
    if any(start < e and s < end for s, e in spans):
        return False
    spans.append((start, end))
    return True


# 성분 이름 뒤에 붙어도 되는 조사(겹침 허용: '으로도', '만으로도', '에서도').
_JOSA = re.compile(r"(?:이|가|은|는|을|를|도|만|의|에|에서|으로|로|와|과|이나|나|이랑|랑|하고|까지|부터|처럼|이면|면|이라|라|같이|보다|에게|한테|마다|뿐|요)+")


# 성분 이름 뒤에 붙는 제품 형태('현미차', '생강청', '홍삼맛', '쌀과자'). 성분으로 적되 낱말은 문장에 남긴다.
_FORM = re.compile(r"(?:농축액|추출물|엑기스|과자|시럽|젤리|분말|가루|진액|캔디|음료|주스|차|청|즙|맛|환|정|티|액)")


def _boundary(text: str, start: int, end: int, names: set[str]) -> str | None:
    """성분 이름이 낱말 경계에 맞는지 판단한다.
    앞: 같은 낱말 안 앞부분이 다른 성분 이름일 때만 허용하고 낱말은 남김('꿀도라지'), 아니면 무시('무보존료').
    뒤: 조사뿐이면 'take'(떼어 냄, '홍삼으로'), 제품 형태(+조사)면 'tag'(성분으로 적고 낱말은 남김, '옥수수수염차로'),
    그 밖이면 None(낱말 일부라 무시)."""
    head = re.search(r"[가-힣]*$", text[:start]).group()
    if head and head not in names:
        return None
    tail = re.match(r"[가-힣]*", text[end:]).group()
    if not tail or _JOSA.fullmatch(tail):
        return "tag" if head else "take"  # '꿀도라지'처럼 성분끼리 붙은 낱말은 쪼개지 않는다
    form = _FORM.match(tail)
    if form and (form.end() == len(tail) or _JOSA.fullmatch(tail[form.end():])):
        return "tag"
    return None


def decompose(text: str, lexicon: Iterable[str] = (), product_ingredients: Iterable[str] = ()) -> Decomposition:
    """광고 문구 → 성분·효능·표현. lexicon은 그래프 원료 이름(두 글자 이상만 씀), product_ingredients는 제품 정보 원료."""
    text = text or ""
    used: list[tuple[int, int]] = []

    names = sorted(set(ingredient_lexicon(lexicon)) | set(product_lexicon(product_ingredients)), key=lambda n: (-len(n), n))
    name_set = set(names)
    ingredients = []
    for name in names:
        for m in re.finditer(re.escape(name), text):
            kind = _boundary(text, m.start(), m.end(), name_set)
            if kind == "tag":
                if not any(m.start() < e and s < m.end() for s, e in used) and name not in ingredients:
                    ingredients.append(name)
            elif kind == "take" and _take(text, used, m.start(), m.end()) and name not in ingredients:
                ingredients.append(name)

    effects = []
    effect_spans = []
    for pattern in (_BODY_CHANGE, _BODY_EFFECT, _EFFECT_PHRASE):
        for m in pattern.finditer(text):
            if any(m.start() < e and s < m.end() for s, e in effect_spans):
                continue
            effect_spans.append((m.start(), m.end()))
            effects.append(m.group(0).strip())
    # 규칙 패턴(_BODY_CHANGE 등)은 공백 없는 문장을 가정한다. 원문에서 못 찾으면 공백을 뺀 문장에서 한 번 더 찾는다.
    if not effects:
        compact = re.sub(r"\s+", "", text)
        for pattern in (_BODY_CHANGE, _BODY_EFFECT):
            effects.extend(m.group(0) for m in pattern.finditer(compact))
    used.extend(effect_spans)

    expressions = []
    for m in _EXPRESSION_MARKERS.finditer(text):
        token = m.group(0).strip()
        if token and token not in expressions:
            expressions.append(token)

    residual = text
    for s, e in sorted(used, reverse=True):
        residual = residual[:s] + " " + residual[e:]
    residual = re.sub(r"\s+", " ", residual).strip(" ,.!?")
    return Decomposition(text=text, ingredients=ingredients, effects=effects, expressions=expressions,
                         residual=residual)
