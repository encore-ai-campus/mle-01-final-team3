"""고시형 원료의 기능성 내용 (guarded_v17_llm에만, 2026-12-16).

배경: 건강기능식품의 4-나(인정 안 된 기능성)·5-아(인정 내용 변경) 가설은 인정 기능 문장과 광고를 비교한다.
개별인정형 원료는 인정번호로 제품 사실 원본에서 인정 기능을 읽지만(product_fact_lookup), 비타민·아연·홍삼·
가르시니아·루테인 같은 고시형 원료는 개별 인정번호가 없어 비교 기준이 없었다(AG-0030 '면역력이 확실하게
올라가는 멀티비타 구미'). 고시형 원료의 기능성은 「건강기능식품의 기준 및 규격」 제3. 1(영양성분)·2(기능성 원료)
각 항목의 '3) (최종)제품의 요건 (1) 기능성 내용'에 적혀 있다. 이 모듈은 그 문장을 원료 이름으로 찾는다.

대비책
  - 원료가 여럿이면: 광고 문구에 특정 원료 이름이 나오면 그 원료의 기능만 쓴다. 없을 때만 모든 원료를 합친다.
  - 제조방법 등 조건이 붙은 기능('[… 제조방법에 한함]')은 conditional로 따로 둔다. 조건부 기능만 맞는 광고는
    인정된 것으로 단정하지 않는다(4-나와 5-아 가설을 둘 다 켠다, legal_llm_fallback.rule_queries).
  - 주원료 목록이 비면 제품명·광고 문구에서 원료 이름을 엄격하게 찾는다(두 글자 이상, 공전 이름이나 별칭).
    찾지 못하면 '인정 기능 모름'으로 둔다(가설을 켜지 않는다).
  - 쓴 원료의 공전 요건 청크를 근거로 덧붙여 판정 단계·사람이 어떤 기능 문장으로 비교했는지 확인하게 한다.

표는 공전 원문에서 만든다. 정답·청크 ID 목록은 쓰지 않는다. 사람이 넣는 별칭은 ALIASES에만 있다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

_STANDARD_FOLDER = "/기준규격/"
_TEST_METHOD_FILE = re.compile(r"기준\s*및\s*규격_\(제[45]\)")
_SECTION_ID = re.compile(r":PG\d+:S(\d+)$")
_HEADING = re.compile(r"(?:^|\s)([12]-\d+)\s+(\S.*)$")
_HEADING_MAX_CHARS = 80
_REQUIREMENT = re.compile(r"^(?:3\)\s*(?:최종)?\s*제품의\s*요건|\(1\)\s*기능성\s*내용)")  # 쪽이 바뀌며 제목이 떨어진 청크 포함
_FUNCTION_BLOCK = re.compile(r"(?:기능성\s*내용|영양성분\s*기능)\s*:?\s*(.*?)(?=\(2\)\s*일일\s*섭취량|\(3\)\s*섭취\s*시|$)")
_ITEM_MARK = re.compile(r"\([가-하]\)\s*")
_PAGE = re.compile(r"-\s*\d+\s*-")
_CONDITION = re.compile(r"\[[^\]]*\]|에\s*한함|에\s*한하여")
_SUFFIX = re.compile(r"(?:추출물|추출분말|함유유지|식이섬유)$")

# 공전 항목 번호로 잇는 별칭(제품·광고에서 흔히 쓰는 이름). 테스트로 하나씩 고정한다.
ALIASES: dict[str, tuple[str, ...]] = {
    "루테인": ("2-26",), "가르시니아": ("2-25",), "오메가3": ("2-16",), "오메가-3": ("2-16",),
    "비타민B군": ("1-6", "1-7", "1-8", "1-9", "1-10", "1-11", "1-12", "1-13"),
    "NAG": ("2-31",), "MSM": ("2-55",), "코엔자임Q10": ("2-9",), "코큐텐": ("2-9",),
    "유산균": ("2-51",), "프로폴리스": ("2-8",),
}


@dataclass(frozen=True)
class NoticeFunction:
    text: str
    conditional: bool


@dataclass(frozen=True)
class NoticeItem:
    number: str
    name: str
    keys: tuple[str, ...]
    chunk_id: str
    functions: tuple[NoticeFunction, ...]


@dataclass(frozen=True)
class NoticeMatch:
    """원료 이름으로 찾은 고시형 기능성. firm은 조건 없는 기능, conditional은 조건부 기능."""
    items: tuple[NoticeItem, ...]
    firm: tuple[str, ...]
    conditional: tuple[str, ...]

    @property
    def chunk_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item.chunk_id for item in self.items))


def _compact(text: str | None) -> str:
    return re.sub(r"\s+", "", text or "")


def _flat(text: str | None) -> str:
    return " ".join((text or "").split())


def _keys(name: str) -> tuple[str, ...]:
    """'밀크씨슬(카르두스 마리아누스) 추출물' → 밀크씨슬추출물, 밀크씨슬, 카르두스마리아누스, …"""
    found = []
    base = _compact(re.sub(r"\([^)]*\)", "", name))
    found.append(base)
    for inner in re.findall(r"\(([^)]*)\)", name):
        for part in re.split(r",|또는", inner):
            found.append(_compact(part))
    for whole in list(found):
        found += [_compact(p) for p in whole.split("/")]
    for key in list(found):
        short = _SUFFIX.sub("", key)
        if short != key:
            found.append(short)
    return tuple(dict.fromkeys(k for k in found if len(k) >= 1 and not k.isdigit()))


def _functions(body: str) -> tuple[NoticeFunction, ...]:
    match = _FUNCTION_BLOCK.search(_flat(body))
    if not match:
        return ()
    block = _PAGE.sub(" ", match.group(1))
    brackets: list[str] = []

    def hide(found: re.Match) -> str:  # 대괄호 안의 '(다)'는 항목 표시가 아니다
        brackets.append(found.group(0))
        return f"\x00{len(brackets) - 1}\x00"

    hidden = re.sub(r"\[[^\]]*\]", hide, block)
    parts = [p.strip(" ,;") for p in _ITEM_MARK.split(hidden) if p.strip(" ,;")]
    out = []
    for part in parts:
        part = re.sub(r"\x00(\d+)\x00", lambda m: brackets[int(m.group(1))], part)
        conditional = bool(_CONDITION.search(part))
        text = _flat(re.sub(r"\[[^\]]*\]", " ", part)).strip(" ,;")
        if text:
            out.append(NoticeFunction(text, conditional))
    return tuple(out)


def _heading(text: str) -> tuple[str, str] | None:
    flat = _flat(text)
    if len(flat) > _HEADING_MAX_CHARS or "···" in flat:
        return None
    match = _HEADING.search(flat)
    if not match:
        return None
    before, after = flat[:match.start(1)], match.group(2)
    # 'NAG(엔에이지, N-아세틸글루코사민, 2-31 N-Acetylglucosamine)': 번호가 괄호 안에 끼어 있다
    name = (before + after).strip(" ,") if before.count("(") > before.count(")") else after
    if "삭제" in _compact(name):
        return None
    return match.group(1), name


def build_notice_table(chunks: Iterable[dict]) -> dict[str, NoticeItem]:
    """공전 항목 번호 → 원료 항목. 같은 문서에서 절 번호 순서로 훑으며 제목 뒤 첫 '제품의 요건'을 잇는다."""
    by_document: dict[str, list[tuple[int, str, str]]] = {}
    for chunk in chunks:
        path = (chunk.get("source_path") or "").replace("\\", "/")
        match = _SECTION_ID.search(chunk["chunk_id"])
        if match and _STANDARD_FOLDER in path and not _TEST_METHOD_FILE.search(path):
            by_document.setdefault(chunk.get("document_id") or chunk["chunk_id"].split(":")[0], []).append(
                (int(match.group(1)), chunk["chunk_id"], (chunk.get("text") or "").strip()))
    table: dict[str, NoticeItem] = {}
    for rows in by_document.values():
        current, taken = None, True
        for _, cid, text in sorted(rows):
            if _REQUIREMENT.match(text):
                functions = _functions(text) if current is not None and not taken else ()
                if functions:  # 제목만 있는 '3) 최종제품의 요건' 청크면 다음 청크를 본다
                    number, name = current
                    table.setdefault(number, NoticeItem(number, _flat(name), _keys(name), cid, functions))
                    taken = True
                continue
            head = _heading(text)
            if head is not None:
                current, taken = head, False
    return table


def _key_pattern(key: str) -> str:
    return re.escape(key) + (r"(?!\d)" if key[-1].isdigit() else "")


def _matches(text: str, table: dict[str, NoticeItem], *, min_len: int = 1, exact: bool = False) -> list[NoticeItem]:
    """text(공백 제거) 안에 이름이 있는 원료. exact면 text 전체가 이름이어야 한다(한 글자 이름 '철' 등)."""
    compact = _compact(text)
    found: dict[str, NoticeItem] = {}
    for item in table.values():
        for key in item.keys:
            if len(key) < min_len:
                continue
            if (compact == key) if (exact or len(key) == 1) else re.search(_key_pattern(key), compact):
                found[item.number] = item
                break
    for alias, numbers in ALIASES.items():
        if len(alias) >= min_len and re.search(_key_pattern(_compact(alias)), compact):
            found.update({n: table[n] for n in numbers if n in table})
    return list(found.values())


def match_notice(table: dict[str, NoticeItem], ingredients: Iterable[str] = (), title: str | None = None,
                 ad_text: str | None = None) -> NoticeMatch | None:
    """주원료(없으면 제품명·광고 문구)로 고시형 원료를 찾고, 광고 문구에 이름이 나온 원료로 좁힌다."""
    if not table:
        return None
    items: dict[str, NoticeItem] = {}
    for ingredient in ingredients or ():
        items.update({i.number: i for i in _matches(ingredient, table)})
    if not items and not list(ingredients or ()):
        # 주원료 목록이 비었을 때만: 두 글자 이상 이름·별칭을 제품명·광고 문구에서 찾는다
        items.update({i.number: i for i in _matches(f"{title or ''} {ad_text or ''}", table, min_len=2)})
    if not items:
        return None
    mentioned = {i.number for i in _matches(ad_text or "", table, min_len=2)} & set(items)
    chosen = [items[n] for n in items if not mentioned or n in mentioned]
    firm = tuple(f.text for item in chosen for f in item.functions if not f.conditional)
    conditional = tuple(f.text for item in chosen for f in item.functions if f.conditional)
    return NoticeMatch(tuple(chosen), firm, conditional)
