"""낱개 용량과 묶음 수의 관계를 읽어 검증기가 아는 표준형("1포 80ml, 30포 구성")으로 바꾼다.

연결말을 하나하나 외우지 않는다. 용량·낱개·묶음을 찾고, 그 사이에 문법 기능을 하는 말(조사·어미·부사)만
있을 때 하나의 관계로 묶는다. 값이 맞는지는 판단하지 않고, 바꾼 문장을 같은 검증기가 처음부터 다시 검사한다.
낱개인지 전체인지 문구에 없는 용량("배즙, 150ml", "150ml 30포")은 기준량을 지어내게 되므로 바꾸지 않는다.
"""
from __future__ import annotations

import re
from typing import Callable, Sequence

UNIT = r"(?:포|팩|봉지|봉|병|캔|정|환|캡슐|스틱|티백|파우치)"
SIZE = r"\d[\d,]*(?:\.\d+)?\s*(?:mg|kg|g|ml|l|밀리그램|그램|밀리리터|리터)"
COUNT = r"\d[\d,]*"
_SIZE = re.compile(rf"(?<![\d.,A-Za-z]){SIZE}(?![A-Za-z])", re.I)
_PACK = re.compile(rf"(?<![가-힣\d.,A-Za-z])(?:(?P<n>{COUNT}|한)\s*(?P<u>{UNIT})(?!\s*(?:하나|한\s*개))|(?P<v>{UNIT})\s*(?:하나|한\s*개))")
_EACH = re.compile(r"씩|각|마다|당|들이|[×xX*]")
# 구성이 아니라 섭취를 말하는 문장. 같은 수도 역할이 달라지므로 건드리지 않는다("80ml씩 30포를 하루에")
_INTAKE = re.compile(r"하루|매일|날마다|식전|식후|아침|저녁|\d\s*(?:일|회|번)|[한두세네]\s*번|드[세시실]|먹|마[시셔]|섭취|복용|챙[기겨]")
_SHAPE = re.compile(r"\s*(?:들이|구성|세트|묶음)")


def _functional(token) -> bool:
    return token.tag[0] in "JESX" or token.tag in ("VCP", "MAG", "MM") or token.form in ("각", "각각") or (
        token.tag == "VV" and token.form in ("담", "넣", "들"))


def _no_new_claim(tokens) -> bool:
    """제품 이름을 뺀 나머지에 새 명사나 한정("산삼", "최대", "이상", "아닌")이 없는지."""
    return all(t.tag[0] in "JES" or t.tag in ("VV", "VA", "VX", "VCP", "XSV", "XSN") or
               (t.tag == "NNG" and i + 1 < len(tokens) and tokens[i + 1].tag == "XSV") for i, t in enumerate(tokens))


def canonical(text: str, tokenize: Callable, names: Sequence[str] = ()) -> str:
    """바꿀 관계가 없으면 원문 그대로. names는 이미 확인 대상인 제품명·원료명이다."""
    text = re.sub(rf"(?<![가-힣])({UNIT})\s*(?:하나|한\s*개)(?=[에의당]|\s)", r"1\1", text)    # "정 하나에" = "1정에"
    if _INTAKE.search(text):
        return text
    sizes = list(_SIZE.finditer(text))
    packs = [(m, 1 if m["n"] == "한" else int(m["n"].replace(",", "")), m["u"]) for m in _PACK.finditer(text) if m["n"]]
    one, many = [p for p in packs if p[1] == 1], [p for p in packs if p[1] != 1]
    if len(sizes) != 1 or len(one) > 1 or len(many) > 1 or len({p[2] for p in packs}) != 1:
        return text
    unit, items = packs[0][2], sorted([m.span() for m in sizes] + [p[0].span() for p in packs])
    start, end = items[0][0], items[-1][1]
    tail = text[end:]
    shape = _SHAPE.match(tail)
    known = items + [m.span() for n in filter(None, names) for m in re.finditer(re.escape(n), text)
                     if not start <= m.start() < end]     # 용량과 포장 사이의 이름은 함량 관계다("80ml의 여주를 담은 한 포")
    if shape:
        known.append((end, end + shape.end()))
    rest = [t for t in tokenize(text) if not any(a <= t.start < b for a, b in known)]
    between = [t for t in rest if start <= t.start < end]
    if not all(_functional(t) for t in between) or not _no_new_claim([t for t in rest if t not in between]):
        return text
    linked = "".join(text[a[1]:b[0]] for a, b in zip(items, items[1:]))
    if not one and not (_EACH.search(linked) or (sizes[0].end() == end and re.match(r"\s*씩", tail))):
        return text
    standard = f"1{unit} {sizes[0].group()}" + (f", {many[0][1]}{unit} 구성" if many else "")
    kept = " ".join(t.form for t in between if t.tag == "MAG" and t.form not in ("각각", "각"))
    tail = tail[shape.end():] if shape and many else tail
    tail = re.sub(r"^\s*씩", "", tail)
    if many and re.match(r"(?:을|를|로|의)(?:\s|$)", tail):
        tail = ("으로" if tail[0] == "로" else tail[0]) + tail[1:]
    if not many:
        tail = re.sub(r"^\s*(?:입니다|이에요|예요)(?=\s*(?:[.,!]|$))", "", tail)
    return " ".join((text[:start] + standard + (" " + kept if kept else "") + tail).split())


def separate_name(text: str, title: str, names: Sequence[str]) -> str:
    """"아몬드추출물을 담은 1병 60정": the count belongs to the bottle, so the name must not become its target.

    Weight or volume stays with an ingredient ("도라지 1병 500g") unless the product itself is called by that name:
    "아몬드 1봉 25g" then means the "구운 아몬드" it names. The changed sentence goes through the whole check again.
    """
    for name in sorted(filter(None, names), key=len, reverse=True):
        own = title.replace(" ", "").endswith(name.replace(" ", ""))
        amount = rf"(?:{COUNT}\s*{UNIT}|{SIZE})" if own else rf"{COUNT}\s*{UNIT}"
        text = re.sub(rf"{re.escape(name)}(?:(?:을|를)\s*담은|\s*제품)?\s*,?\s+(?=(?:1|한)\s*{UNIT}\s*{amount}(?![A-Za-z]))",
                      lambda m: (title + " " if own and not text[:m.end()].rstrip(" ,").endswith(title) else
                                 m.group() if own else name + ", "), text, flags=re.I)
    return text


# "240ml 한 캔 산삼", "25g 한 봉의 비타민C": 수량 바로 뒤의 명사는 그 안에 담긴 것으로 읽힌다.
# 원료인지 일상어("한 포의 여유")인지는 여기서 정하지 않고, 검증기의 "담은 ~" 자리 검사에 맡긴다.
_CONTENT = re.compile(rf"(?P<q>{SIZE}\s*(?:한|1)\s*{UNIT}|(?<![가-힣])(?:한|1)\s*{UNIT}\s*{SIZE}|(?<![\d.,]){COUNT}\s*{UNIT})"
                      r"\s*(?:의|가득)?\s+(?=[가-힣A-Za-z])(?!구성|세트|묶음|포장|담|넣|들|가득)", re.I)


def as_contents(text: str) -> str:
    return _CONTENT.sub(lambda m: f"{m['q']}에 담은 ", text)
