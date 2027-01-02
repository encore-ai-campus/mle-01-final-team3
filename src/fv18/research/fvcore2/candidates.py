"""규칙 수치 후보를 원문 위치와 함께 만든다. 검증기가 직접 부르므로 추출기가 후보를 없앨 수 없다.

값·단위·범위·낱개 기준은 CP49.1의 extract_amounts를 그대로 읽는다. 여기서 더하는 것은 위치, 기간 종류,
100g당 기준, 기준 표지("1정에", "1회"), 범위 묶기다.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from decimal import Decimal

from . import TREE  # noqa: F401  (경로·기준표 설정)
from fvsrc.guardrail import suggestion_check as sc

_PERIOD_UNITS = ("일", "주", "시간", "분", "개월", "년")
_MARKER_GAP = re.compile(r"\s*(?:당|마다|에는|에|:)?\s*(?:[가-힣A-Za-z]+\s*){0,3}?[\s:(]*$")
_DOSE_GAP = re.compile(r"\s*(?:당|에|:)?\s*(?:[가-힣A-Za-z]+\s*){0,3}?[\s:(]*$")
_PER_AMOUNT = re.compile(r"\s*(?:당|기준)")
_LIMIT_BEFORE = re.compile(r"(?:최대|많아도)\s*(?:섭취량\s*)?$")
_LIMIT_AFTER = re.compile(r"\s*(?:을|를)?\s*(?:이하|이내|까지|넘지|초과하지)")
_OVER = re.compile(r"\s*(?:도|을|를)?\s*넘(?:게|는|어|은)")
_RANGE_GAP = re.compile(r"\s*[~∼～\-]\s*")
_DAY_BEFORE = re.compile(r"(?:하루|매일)(?:를|동안|\s동안)\s*$")
_DAY_AFTER = re.compile(r"\s*(?:을|를)?\s*(?:씩\s*)?(?:하루|매일)(?:에|마다)")
_PERMITTED = re.compile(r"\s*(?:도|까지|정도)?\s*(?:정도\s*)?(?:는\s*)?(?:괜찮|가능|돼|됩니다|문제\s*없)")
_TONG = re.compile(r"(?<![가-힣])(?:한|1)\s*통(?:당|마다|에는|에)\s*(?:[가-힣A-Za-z]+\s*){0,3}$")
_SALES = re.compile(r"품절|판매|완판|매진|팔[렸린]")
_PROCESS = re.compile(r"숙성|달[여인]|우[려린]|발효|끓|졸[여인]|재[운워]|건조|말[린려]|고아|담가|담근")
_EFFECT = re.compile(r"효과|개선|변화|달라|좋아|빠[지져]|낫")


@dataclass
class Candidate:
    value: str
    unit: str
    bound: str
    value_high: str
    start: int
    end: int
    surface: str
    basis: str          # 문장에 적힌 기준. 없으면 ""
    context_role: str   # 문장이 정해 주는 역할. 없으면 ""
    head: str           # CP49.1이 앞에서 읽은 대상 낱말 (기존 추출기 A가 쓴다)
    sense: object = None
    marker: str = ""    # 다른 수치의 기준 표지이면 그 기준. 스스로는 검증하지 않는다

    def key(self) -> tuple:
        return (str(Decimal(self.value).normalize()), self.unit)


def normalize_period(value: str, unit: str) -> tuple[str, str]:
    """1주 = 7일. 개월·년은 일수가 정해지지 않아 환산하지 않는다."""
    return (str(Decimal(value) * 7), "일") if unit == "주" else (value, unit)


def _aligner(original: str, changed: str):
    """digitize로 길이가 달라진 문자열의 위치를 원문 위치로 옮긴다."""
    blocks = difflib.SequenceMatcher(None, changed, original, autojunk=False).get_opcodes()

    def to_original(position: int, end: bool = False) -> int:
        probe = position - 1 if end else position
        for tag, i1, i2, j1, j2 in blocks:
            if i1 <= probe < i2:
                if tag == "equal":
                    return j1 + (probe - i1) + (1 if end else 0)
                return j2 if end else j1
        return len(original)

    return to_original


def _positions(text: str, title: str) -> tuple[list, str]:
    """extract_amounts와 같은 순서로 (수치, 정규화 문자열의 시작, 끝)."""
    norm = sc._normalize(text)
    changed = sc.digitize(norm)
    amounts = sc.extract_amounts(text, title)
    spans, cursor = [], 0
    for raw in sc._SEGMENT.split(changed):
        offset = changed.index(raw, cursor)
        cursor = offset + len(raw)
        segment = sc._CONTAINER.sub(lambda m: m[0][:m.end(1) - m.start()] + " " * (m.end() - m.end(1)), raw)
        names = [m.span() for m in sc._NAME_NUMBER.finditer(segment)]
        for match in sc.QUANTITY_RE.finditer(segment):
            if not any(a <= match.start() < b for a, b in names):
                stripped = len(match.group().rstrip())
                spans.append((offset + match.start(), offset + match.start() + stripped, offset, offset + len(raw)))
    assert len(spans) == len(amounts), ("위치 수가 다르다", text, len(spans), len(amounts))
    return list(zip(amounts, spans)), changed


def candidates(text: str, title: str = "") -> list[Candidate]:
    text_for_rules = re.sub(r"365(\s*)일", lambda m: "   " + m[1] + " ", text)
    squashed = re.sub(r"\s+", "", title)
    found, changed = _positions(text_for_rules, squashed)
    original = sc._normalize(text_for_rules)
    to_original = _aligner(original, changed)
    out, sentence_of = [], []
    for ((value, unit, bound), head, after, _, sense), (start, end, seg_start, seg_end) in found:
        value, unit = str(value), unit
        value, unit = normalize_period(value, unit)
        before_text, after_text = changed[seg_start:start], changed[end:seg_end]
        target = "".join(head) or sc._object_phrase(after)
        target = re.sub(r"\s+", "", target)
        context = ""
        if sense.total:
            context = "total"
        elif unit == "%":
            context = "ratio"
        elif unit in _PERIOD_UNITS:
            tail = changed[end:seg_end]
            context = ("sales_period" if _SALES.search(tail) else "process" if _PROCESS.search(changed[seg_start:seg_end])
                       else "effect_period" if _EFFECT.search(tail) else "period")
        elif unit == "회" and sense.role == "daily_total":
            context = "freq"
        elif sense.role == "daily_total":
            context = "daily"
        elif sense.role == "per_dose":
            context = "per_dose"
        if context in ("", "total") and unit not in _PERIOD_UNITS and (
                _DAY_BEFORE.search(before_text) or _DAY_AFTER.match(after_text)):
            context = "daily"
        if context == "daily" and _PERMITTED.match(after_text):  # 먹어도 된다는 말은 허용량 주장이다
            context = "max_limit"
        if (context in ("daily", "per_dose") or (unit not in _PERIOD_UNITS and bound in ("<=", "<"))) and (
                _LIMIT_BEFORE.search(before_text) or _LIMIT_AFTER.match(after_text)):
            context = "max_limit"
        basis = f"unit:{sense.basis}" if sense.basis else ("unit:통" if _TONG.search(before_text) else "")
        if not bound and _OVER.match(after_text):  # "20g도 넘는", "60캡슐 넘게"
            bound = ">"
        s, e = to_original(start), to_original(end, end=True)
        out.append(Candidate(value, unit, bound, "", s, e, original[s:e], basis, context, target, sense))
        sentence_of.append((seg_start, start, end))

    _mark_bases(out, sentence_of, changed)
    return _merge_ranges(out, original)


def _mark_bases(out: list, spans: list, changed: str) -> None:
    for i, c in enumerate(out):
        _, start, end = spans[i]
        following = [j for j in range(i + 1, len(out)) if spans[j][0] == spans[i][0]]
        if not following:
            continue
        j = following[0]
        gap = changed[end:spans[j][1]]
        if c.unit in ("mass", "volume") and (m := _PER_AMOUNT.match(gap)):  # "100g당", "100ml 기준"
            c.marker = f"per:{Decimal(c.value).normalize():f}{c.unit}"
            for k in following:
                out[k].basis = c.marker
        elif c.unit == "회" and out[j].unit != "회" and Decimal(c.value) == 1 and _DOSE_GAP.fullmatch(gap):  # "1회 2정"
            c.marker = "dose"
            out[j].context_role = out[j].context_role or "per_dose"
        elif (c.unit in sc._COUNT_UNITS and c.unit != "회" and Decimal(c.value) == 1
              and (out[j].unit in ("mass", "volume") or (out[j].unit in sc._COUNT_UNITS and out[j].unit not in (c.unit, "회")))
              and _MARKER_GAP.fullmatch(gap)):  # "1정에 비타민 C 100mg", "1포 80ml"
            c.marker = f"unit:{c.unit}"
            out[j].basis = out[j].basis or c.marker


def _merge_ranges(out: list, original: str) -> list:
    """"2~3회"는 수치 둘이 아니라 범위 하나다."""
    merged, i = [], 0
    while i < len(out):
        c = out[i]
        if i + 1 < len(out) and not c.unit and out[i + 1].unit and _RANGE_GAP.fullmatch(original[c.end:out[i + 1].start]):
            high = out[i + 1]
            c.value_high, c.bound, c.end, c.unit = high.value, "range", high.end, high.unit
            c.surface = original[c.start:c.end]
            c.context_role = high.context_role or c.context_role  # 단위가 붙은 쪽의 문맥
            c.head, c.sense = high.head or c.head, high.sense
            c.basis = c.basis or high.basis
            merged.append(c)
            i += 2
            continue
        merged.append(c)
        i += 1
    return merged
