"""건강기능식품 문구에 쓴 인정 기능성이 공식 문구 그대로인지 본다. 규칙만 쓰고 모델은 쓰지 않는다.

- 공식 문구를 한 글자도 줄이지 않고(띄어쓰기와 "있음/있는/있습니다"만 다르게) 쓰고 나머지가 제품명뿐이면 인정 문구로 본다
- 줄이거나 바꿔 쓴 문구는 뜻이 같은지 확인하지 않는다. 추천이면 공식 문구로 바꾸고, 사람이 쓴 문구면 보류한다
  ("건조한 눈을 개선하여"를 빼면 인정 범위보다 넓은 말이 된다)
- 조건·예외·출처 설명이 함께 적힌 기록은 어디까지가 표시 문구인지 정하지 않는다. 이런 기록은 다루지 않는다
"""
from __future__ import annotations

import re
from collections.abc import Sequence

from . import registered

_GRADE = re.compile(r"\s*\((?:[^()]*(?:기능|등급)[^()]*)\)\s*$")          # "(기타기능II)", "(생리활성기능 2등급)"
_PLAIN = re.compile(r"[가-힣A-Za-z0-9·\-\s]+도움을\s?줄\s?수\s?있(?:음|습니다)")
_IDENTIFIER = ("인정번호 ", "원료명 ")      # 어느 기록인지 가리키는 말. 그 밖의 조건은 문구만 옮기면 빠진다
_ENDING = r"(?:음|습니다|어요|는)"
_PARTICLE = r"(?:은|는|이|가)?"
_JOINING = re.compile(r"(?:을|를|줄|수|있[가-힣]*|위한|위해|위하여|에|도움[가-힣]*)$")


def phrase(fact: dict) -> str | None:
    """이 기록에서 광고에 그대로 옮길 수 있는 문장. 한 문장으로 끝나지 않거나 따로 적힌 적용 조건이 있으면 None."""
    if any(not c.startswith(_IDENTIFIER) for c in fact.get("conditions") or []):
        return None
    text = _GRADE.sub("", (fact.get("factText") or "").strip()).rstrip(". ").strip()
    return text if _PLAIN.fullmatch(text) else None


def _stem(official: str) -> str:
    return re.sub(r"(?:음|습니다)$", "", official)


def quoted(text: str, facts: Sequence[dict]) -> list[tuple[int, int, int, dict]]:
    """(시작, 어간 끝, 어미 끝, 기록): 공식 문구를 온전히 옮긴 자리. 뒤에서 뜻을 뒤집는 말은 어미로 치지 않는다."""
    out = []
    for fact in facts:
        if official := phrase(fact):
            pattern = r"\s*".join(map(re.escape, re.sub(r"\s", "", _stem(official))))
            out += [(m.start(), m.end(1), m.end(), fact) for m in re.finditer(rf"(?<![가-힣A-Za-z0-9])({pattern}){_ENDING}(?=\W|$)", text)]
    return sorted(out, key=lambda q: q[:3])


def _names(product: registered.Product) -> list[str]:
    title = product.title.strip()
    words = title.split()
    return sorted({n for n in (title, title.replace(" ", ""), *(w for w in words[-1:] if len(w) > 1)) if n}, key=len, reverse=True)


def beside(text: str, a: int, b: int, spans, product: registered.Product) -> list[tuple[int, int]] | None:
    """[a, b) 절에서 인정 문구 밖의 자리. 제품명뿐이면 그 목록, 다른 말이 있으면 None."""
    holes, at = [], a
    for start, _, end, _ in [q for q in spans if a <= q[0] and q[2] <= b]:
        holes.append((at, start))
        at = end
    holes.append((at, b))
    name = "|".join(map(re.escape, _names(product)))
    for x, y in holes:
        if text[x:y].strip(" .,!·") and not (name and re.fullmatch(rf"[\s.,!·]*(?:{name}){_PARTICLE}[\s.,!·]*", text[x:y])):
            return None
    return [(x, y) for x, y in holes if any(c.isalnum() for c in text[x:y])]


def rewrite(text: str, facts: Sequence[dict], product: registered.Product, seen=()) -> str:
    """추천 문구가 인정 기능성을 줄이거나 바꿔 썼으면 공식 문구로 바꾼다. 인정 밖의 말이 섞였으면 고치지 않고 검증에 맡긴다."""
    official = [p for f in facts if (p := phrase(f))]
    if not official or quoted(text, facts):
        return text
    said = text
    for name in _names(product):
        said = said.replace(name, " " * len(name))
    used = [m.group() for m in registered._NEVER.finditer(said.replace("건강기능식품", " " * 6)) if m.group() != "도움"]
    fits = [p for p in official if used and all(u in p for u in used)]
    if not fits:
        return text
    best = max(fits, key=lambda p: len({w for w in re.findall(r"[가-힣]+", said) if any(w[:2] == o[:2] for o in re.findall(r"[가-힣]+", p))}))
    known = re.findall(r"[가-힣A-Za-z0-9]+", best)
    reading = registered.read(text, product)
    if any(s.relation != registered.MATCH for s in reading.statements) or any(
            not (_JOINING.search(w) or any(registered.same_word(w, k) for k in known)) for w in (text[a:b] for a, b in reading.unread)):
        return text
    for made in (f"{product.title.strip()}, {best}", best):
        if made not in seen:
            return made
    return f"{product.title.strip()}, {best}"
