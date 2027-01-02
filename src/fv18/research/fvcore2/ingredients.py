"""원료 검사 보강. 원료 사전을 일괄 차단하지 않고, 담겼다고 말하는 자리의 낱말만 기존 방식으로 대조한다.

CP49.1의 자리 검사(grounding)는 "석청이 스민"처럼 내용물이 주어인 동사를 보지 않았다. 사전에 "석청"은 없으므로
사전이 아니라 자리로 막는다. 일상어("정성이 스민")는 기존 일상어 목록이 그대로 통과시킨다.
"""
from __future__ import annotations

from . import TREE  # noqa: F401
from fvsrc.guardrail import grounding as g
from fvsrc.guardrail import suggestion_check as sc

SUBJECT_VERBS = frozenset(("스미", "스며들", "깃들", "녹아들", "배어들"))
# 원료 주장이 아닌데 낱말로 잡히는 말. "의"는 "90%의"를 형태소 분석기가 명사로 읽는 경우다
NOT_A_CLAIM = frozenset(("함량", "함유량", "의"))
_NOUN = ("NNG", "NNP", "SL", "XSN", "NNB")


def _subject_words(text: str) -> list[list]:
    """동사 앞 "…이/가"의 어절들. "석청 향이"는 석청·향. 꾸미는 말("깊은")에서 멈춘다."""
    tokens = g._analyzer().tokenize(text)
    found = []
    for i, token in enumerate(tokens):
        if not (token.tag.startswith("VV") and token.form in SUBJECT_VERBS):
            continue
        j = i - 1
        while j >= 0 and tokens[j].tag == "MAG":
            j -= 1
        if j < 0 or tokens[j].tag not in ("JKS", "JX"):
            continue
        end = tokens[j].start
        for _ in range(3):
            start = max(text.rfind(c, 0, end) for c in " \n,.!?") + 1
            inside = [t for t in tokens if start <= t.start < end]
            if inside and inside[-1].tag == "JKG":  # "가을의"
                inside = inside[:-1]
            if not inside or inside[-1].tag not in _NOUN:
                break
            found.append((text[start:inside[-1].start + inside[-1].len], [t.form for t in inside if t.tag in _NOUN]))
            end = len(text[:start].rstrip(" "))
            if end == 0 or text[end - 1] in ",.!?\n":
                break
    return found


def subject_contents(text: str, facts: list[str]) -> list[str]:
    """"X가 스민"의 X 중 제품 정보에도 일상어에도 없는 낱말."""
    values = [v for v in facts if isinstance(v, str) and v.strip()]
    joined = g._squash(" ".join(values))
    allowed = (g.GENERIC - g._EDIBLE) | {f for v in values for w in g._words(v) for f, _ in w}
    return [word for word, parts in _subject_words(text)
            if g._squash(word) not in joined and not all(
                p in allowed or sc._NOT_SUBSTANCE.fullmatch(p) or sc._NOMINAL.fullmatch(p) for p in parts)]


def only_measure_words(text: str, facts: list[str], names: list[str], health_functional: bool) -> bool:
    """근거 대조에서 걸린 낱말이 "도라지 함량 90%의"의 "함량"·"의"뿐인가. 원료 주장이 아니다."""
    terms = g.claim_terms(text, facts, names=names, health_functional=health_functional)
    return bool(terms) and set(terms) <= NOT_A_CLAIM
