"""건강기능식품 광고의 기능성 표현이 확인된 인정 기능성 안에 있는지 대조한다. 판정은 바꾸지 않는다.

표현 목록을 두지 않고 두 글의 관계만 본다.
- "…에 도움"이 가리키는 대상이 인정 기능성 어디에도 없으면 인정 밖이다 (간 건강 원료에 "체지방 감소에 도움").
- 대상은 같은데 인정 문구에 붙은 조건이 광고에 없으면 범위를 넓힌 것이다 ("자외선에 의한"을 뺀 피부 손상).
"도움"은 고시가 정한 기능성 표시 형식이다. 이 형식을 벗어난 효능 표현은 판정 모델과 추천 검사가 본다.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Sequence

_NOUN = ("NNG", "NNP", "SL", "XR")
_PHRASE = (*_NOUN, "JKB", "JKG", "JC", "JKO", "XSN", "XPN", "MAJ", "SP")
_FORM = {"건강", "유지", "도움", "기타", "기능", "원료"}   # 인정 문구의 형식에 쓰는 말. 이것만 같으면 같은 기능이 아니다
_NOTE = re.compile(r"\([^)]*\)|\[[^\]]*\]")


def _nouns(tokens) -> set[str]:
    return {t.form for t in tokens if t.tag in _NOUN}


def _targets(tokens) -> list[tuple[list[str], int, int]]:
    """'…에 도움' 바로 앞에 붙은 명사구(뒤에서부터)와 그 위치."""
    out = []
    for i, token in enumerate(tokens):
        if not (token.form == "도움" and token.tag == "NNG" and i and tokens[i - 1].tag == "JKB"):
            continue
        j, found = i - 1, []
        while j >= 0 and tokens[j].tag in _PHRASE and not (
                tokens[j].tag == "JKB" and j != i - 1 and not tokens[j].form.endswith("로부터")):
            if tokens[j].tag in _NOUN:
                found.append(tokens[j].form)
            elif tokens[j].tag in ("JC", "MAJ") and found:      # "기억력 개선과 혈행 개선": 하나씩 본다
                out.append((found, tokens[j + 1].start, token.start + token.len))
                found = []
            j -= 1
        if found:
            while tokens[j + 1].tag == "SP":        # 쉼표에서 멈추면 위치는 그다음 말부터다
                j += 1
            out.append((found, tokens[j + 1].start, token.start + token.len))
    return out


def beyond_recognition(text: str, facts: Sequence[str], tokenize: Callable) -> list[str]:
    """인정 기능성과 맞지 않는 광고 표현. 견줄 인정 기능성이 없으면 빈 목록."""
    recognized = [_nouns(tokenize(part)) - _FORM for fact in facts for part in re.split(r";|\. ", _NOTE.sub("", fact))]
    recognized = [r for r in recognized if r]
    if not recognized:
        return []
    tokens = tokenize(text)
    written, out = _nouns(tokens), []
    for target, start, end in _targets(tokens):
        named = [form for form in target if form not in _FORM]
        about = set(named[1:] or named)     # "혈행 개선"에서 "개선"만 같은 것은 같은 기능이 아니다
        shared = max(len(about & r) for r in recognized)
        if named and not (shared and any(r <= written for r in recognized if len(about & r) == shared)):
            out.append(text[start:end])
    return [value for value in out if not any(value != other and value in other for other in out)]
