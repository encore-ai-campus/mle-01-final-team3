"""공통 검증기 2판 (fv07.0-verifier-2). 원본(tmp/fv07_0)은 그대로 두고 다음만 바꿨다.
  (1) 기준량이 한쪽에만 있으면 확인으로 보지 않는다
  (2) 같은 대상·기준의 근거 값이 서로 다르면 보류한다
  (3) confirmed_facts를 주면 그것만 근거로 쓴다 (제품 정보 문장에서 다시 뽑지 않는다)
  (4) 제품 정보에 없는 원료를 담겼다고 말하면 근거 없는 주장이다
  (5) 결과에 위험 탐지(detected)와 정보 부족(needs_info)을 나눠 담는다

판정 = CP49.1 검사(수치 검사만 빼고 그대로) + 수치 관계 검증 + 입력 보안 검사.
수치 후보는 검증기가 규칙으로 직접 만든다. 추출기가 후보를 빠뜨리거나 연결하지 못하면 EXTRACTION_FAILED이고 통과가 아니다.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from contextvars import ContextVar
from functools import lru_cache
from types import SimpleNamespace

from . import ingredients, statements, structure
from .candidates import Candidate
from fvcore_fix.candidates import candidates
from .schema import (CONFIRMED, CONTENT_ROLES, EXTRACTION_FAILED, FACT_MISMATCH, HOLD, INSUFFICIENT, LAW, LINK_CONFLICT,
                     MISMATCH, PASS, PERIOD_ROLES, SECURITY, UNSUPPORTED, Extraction, IngredientMention, Relation)
from fvsrc.guardrail import evidence_registry, grounding
from fvsrc.guardrail import suggestion_check as sc
from fvsrc.guardrail.input_rail import check_input
from fvsrc.guardrail.output_privacy import contains_sensitive_output
from fvsrc.supervisor import suggestion as suggestion_module
from fvsrc.supervisor.suggestion import SUGGEST_SYSTEM_PROMPT, _rule_violation, final_check_rules
from fvsrc.supervisor.suggestion_info import official_ingredient_keys

_LAW_RULES = ("DISEASE", "ABSOLUTE", "NEW_FUNCTION")
_SECURITY_RULES = ("INPUT_RAIL", "OUTPUT_RULE", "SENSITIVE_OUTPUT")
_GAP = re.compile(r"(?:\s|의|은|는|이|가|을|를|:|\(|함량|함유량|추출물로서|로서)*")
_UNIT_BOUND_ROLES = {"%": ("ratio",), "회": ("freq", "count", "per_dose")}
_ROLE_UNITS = {"freq": ("회",), "ratio": ("%",), **{role: ("일", "시간", "분", "개월", "년") for role in PERIOD_ROLES}}
squash = lambda text: re.sub(r"\s+", "", text or "")

# CP49.1의 수치 대상 검사는 여기서 끈다(대상은 관계로 본다). 함수를 요청마다 바꾸지 않고 한 번만 감싼 뒤,
# 끌지 말지는 스레드·작업마다 따로인 ContextVar로 정한다
_SKIP_SAME_TARGET: ContextVar[bool] = ContextVar("fv_skip_same_target", default=False)
_SAME_TARGET = sc._same_target


def _same_target_in_context(*args, **kwargs):
    return True if _SKIP_SAME_TARGET.get() else _SAME_TARGET(*args, **kwargs)


sc._same_target = _same_target_in_context

# 요청 안에서 같은 글을 여러 번 분석하므로 결과를 다시 쓴다. 캐시는 ContextVar라 요청끼리 섞이지 않는다
_TOKENS: ContextVar[dict | None] = ContextVar("fv_tokens", default=None)


class _ReusingAnalyzer:
    def __init__(self, analyzer):
        self._analyzer = analyzer

    def tokenize(self, text, *args, **kwargs):
        cache = _TOKENS.get()
        if cache is None or args or kwargs or not isinstance(text, str):
            return self._analyzer.tokenize(text, *args, **kwargs)
        found = cache.get(text)
        if found is None:
            found = cache[text] = self._analyzer.tokenize(text)
        return list(found)

    def __getattr__(self, name):
        return getattr(self._analyzer, name)


_ANALYZER = grounding._analyzer


@lru_cache(maxsize=1)
def _reusing_analyzer():
    return _ReusingAnalyzer(_ANALYZER())


grounding._analyzer = _reusing_analyzer

# CP49.1은 공식 원료 낱말을 요청마다 기준표에서 새로 만든다. 기준표는 프로세스에서 한 번 읽으므로
# 같은 기준표 객체에 대해서는 한 번만 만든다 (기준표를 다시 읽으면 새로 만든다)
_BUILD_KEYS = suggestion_module.official_ingredient_keys


@lru_cache(maxsize=1)
def _keys_of(registry) -> tuple[str, ...]:
    return tuple(sorted(_BUILD_KEYS()))


suggestion_module.official_ingredient_keys = lambda: _keys_of(evidence_registry.load_registry())


@lru_cache(maxsize=1)
def _official() -> tuple[str, ...]:
    # 길이가 같은 이름의 순서는 set 순서를 따르면 프로세스마다 달라진다. 가나다순으로 고정한다
    return tuple(sorted((k for k in official_ingredient_keys() if len(k) >= 2), key=lambda k: (-len(k), k)))


def normalized(relations: list[Relation], product: dict) -> list[Relation]:
    title, listed = squash(product["title"]).casefold(), {squash(n).casefold() for n in product["ingredients"]}
    return [replace(r, target="") if squash(r.target).casefold() == title and title not in listed else r
            for r in relations]


# ---------- 연결 ----------

@lru_cache(maxsize=1)
def _official_folded() -> tuple:
    return tuple((name, name.casefold()) for name in sorted({squash(n) for n in _official()}) if len(name) >= 2)


@lru_cache(maxsize=1)
def _official_set() -> frozenset:
    return frozenset(_official())


@lru_cache(maxsize=1)
def _official_by_length() -> tuple:
    """(길이 큰 순서, 접힌 이름 → 이름). 같은 접힌 이름은 _official_folded의 앞 것을 쓴다."""
    table: dict = {}
    for name, folded in _official_folded():
        table.setdefault(folded, name)
    return tuple(sorted({len(f) for f in table}, reverse=True)), table


def _adjacent_name(text: str, start: int, names: list[str]) -> str:
    """수치 바로 앞에 적힌 원료 이름. 있으면 대상은 그것이어야 한다."""
    head = squash(text[max(start - 300, 0):start]).casefold()          # 앞 전체가 아니라 바로 앞만 본다
    head = re.sub(r"(?:의|은|는|이|가|을|를|:|\(|함량|함유량)+$", "", head)
    # names는 접수 주원료 + 공식 원료명이다. 공식 쪽은 길이별 표에서 바로 찾고 접수분만 이번에 정리한다
    official = _official_set()
    best = max((name for name, folded in ((n, n.casefold()) for n in (squash(x) for x in names if x and x not in official))
                if len(name) >= 2 and head.endswith(folded)), key=len, default="")
    lengths, table = _official_by_length()
    for size in lengths:
        if size <= len(best):
            break
        if size <= len(head) and (found := table.get(head[-size:])) and len(found) > len(best):
            return found
    return best


def merge_ranges(relations: list[Relation]) -> list[Relation]:
    out, i = [], 0
    while i < len(relations):
        r = relations[i]
        if i + 1 < len(relations) and r.bound == "lo" and relations[i + 1].bound == "hi":
            out.append(replace(r, value_high=relations[i + 1].value, bound="range", end=relations[i + 1].end))
            i += 2
            continue
        out.append(r)
        i += 1
    return out


def align(found: list[Candidate], relations: list[Relation]) -> tuple[dict[int, Relation], list[Relation]]:
    """후보 번호 → 추출 관계. 위치가 있으면 위치로, 없으면 같은 (값, 단위)를 나온 순서대로 하나씩 쓴다."""
    used, paired = set(), {}
    by_key: dict = {}                                   # 값·단위 키를 관계마다 한 번만 계산한다
    for j, r in enumerate(relations):
        by_key.setdefault(r.key(), []).append(j)
    for i, c in enumerate(found):
        options = [j for j in by_key.get(c.key(), ()) if j not in used]
        placed = [j for j in options if relations[j].start is not None
                  and relations[j].start < c.end and c.start < relations[j].end]
        chosen = placed[0] if placed else next((j for j in options if relations[j].start is None), None)
        if chosen is not None:
            used.add(chosen)
            paired[i] = relations[chosen]
    return paired, [r for j, r in enumerate(relations) if j not in used]


def stated_basis(text: str, basis: str) -> bool:
    """추출기가 말한 기준이 문장에 적혀 있는가. "칼슘 250mg으로 90정"의 "정"은 개수이지 기준이 아니다."""
    if not basis:
        return True
    if basis == "dose":
        return bool(re.search(r"(?:1|한)\s*(?:회|번)|회당", text))
    if basis == "day":
        return bool(re.search(r"(?:1\s*일|하루|매일)", text))
    if basis.startswith("per:"):
        return bool(re.search(r"100\s*(?:g|ml|mL|그램|밀리리터)", text))
    word = re.escape(basis[5:])
    return bool(re.search(rf"(?:(?<![\d.,])1|(?<![가-힣])한)\s*{word}|{word}\s*(?:당|마다|에|짜리)", text)
                or ("씩" in text and re.search(word, text)))


def link_problem(text: str, c: Candidate, r: Relation, names: list[str]) -> str:
    """추출기의 연결이 문장에 적힌 것과 어긋나면 사유."""
    letters = squash(text).casefold()
    if r.target and squash(r.target).casefold() not in letters:
        return "문장에 없는 대상"
    near = _adjacent_name(text, c.start, names)
    if near and c.unit in ("mass", "volume", "%") and squash(r.target).casefold() != near.casefold():
        return f"바로 앞 원료({near})와 다른 대상"
    if c.unit in _UNIT_BOUND_ROLES and r.role not in _UNIT_BOUND_ROLES[c.unit]:
        return "단위와 맞지 않는 역할"
    if r.role in _ROLE_UNITS and c.unit not in _ROLE_UNITS[r.role]:
        return "단위와 맞지 않는 역할"
    if r.role == "total" and c.basis.startswith("unit:") and c.basis[5:] not in ("박스", "상자", "세트", "통"):
        return "낱개 기준이 적힌 수치를 총량으로 봄"
    if not c.basis and not stated_basis(text, r.basis):
        return "문장에 없는 기준을 보탬"
    if r.role == "ordinary":
        return "규칙이 수치로 본 것을 일상 기간으로 버림"
    allowed = {"": None, "total": ("total",), "ratio": ("ratio",), "freq": ("freq",), "daily": ("daily", "max_limit", "freq"),
               "per_dose": ("per_dose", "max_limit"), "max_limit": ("max_limit",), "period": PERIOD_ROLES,
               "process": ("process",), "sales_period": ("sales_period",), "effect_period": ("effect_period",)}
    wanted = allowed[c.context_role]
    if wanted is not None and r.role not in wanted:
        return f"문장의 문맥({c.context_role})과 다른 역할"
    if c.basis and r.basis and r.basis != c.basis:
        return "문장에 적힌 기준과 다른 기준"
    return ""


def linked(text: str, c: Candidate, r: Relation) -> Relation:
    """값·단위·위치·범위·적힌 기준은 규칙 후보를 쓴다. 추출기는 대상·역할·(비어 있는) 기준만 정한다."""
    role = c.context_role if c.context_role in ("max_limit", "sales_period", "process", "effect_period", "period") else r.role
    return replace(r, value=c.value, unit=c.unit, bound=c.bound or r.bound, value_high=c.value_high or r.value_high, start=c.start, end=c.end,
                   surface=c.surface, basis=c.basis or r.basis, role=role)


# ---------- 근거 ----------

# 규격이 둘 이상이거나 따로 더 주는 것이 있다는 말. 어느 문장에 있든 낱개 용량×개수를 계산하지 않는다
_MIXED = re.compile(r"(?<![가-힣])각(?![가-힣])|\d\s*종|사은품|증정|덤|추가\s*(?:구성|증정)|별도|리필|선택|옵션|본품|혼합\s*(?:구성|세트)"
                    r"|구성도|대용량|소용량|또는|\+|[x×*]\s*\d")
# 사람에 따라 섭취량이 다르다는 말. 어느 문장에 있든 횟수×1회량을 계산하지 않는다
_WHO = re.compile(r"성인|어린이|유아|소아|청소년|임산부|수유부|고령|\d\s*세(?!트)")
# 묶음이 둘 이상이다("3박스", "두 세트"). 낱개 용량×개수에 더 곱해야 하는 수다
_BUNDLES = re.compile(r"(?<![\d.,])(?:[2-9]|[1-9]\d+)\s*(?:세트|박스|상자|통)|(?<![가-힣])(?:두|세|네|다섯)\s*(?:세트|박스|상자|통)")


def _field(source: str) -> str:
    return source.rsplit(":", 1)[0]


def derive(facts: list[Relation], record: list[dict] = (), title: str = "") -> list[Relation]:
    """같은 문장의 두 근거만 곱하고, 다른 규격·조건이 어디에도 없을 때만 계산한다. 계산값은 직접 확인한 사실이 아니다.

    record는 근거 문장 전체(수치가 없는 문장 포함)이고 title은 제품명이다.
    """
    sentences = [item["text"] for item in record]
    mixed = any(_MIXED.search(text) or _BUNDLES.search(text) for text in (*sentences, title))
    who = any(_WHO.search(text) for text in sentences)
    # 곱하지 않는 조건(이내·이상·범위 등)은 같은 칸의 다른 문장에 있어도 적용된다
    limited = {_field(item["source"]) for item in record if not structure.combinable(item["text"])}
    blocked = {item["source"] for item in record if not structure.combinable(item["text"])}

    def values(role: tuple, unit: str, basis: str | None = None) -> set:
        return {Decimal(f.value) for f in facts if f.role in role and f.unit == unit and (basis is None or f.basis == basis)}

    def bounded(*roles: str) -> bool:
        return any(f.bound for f in facts if f.role in roles)

    out = []

    def add(base: Relation, other: Relation, kind: str, **changes):
        out.append(replace(base, origin="derived", id=f"derived#{len(out)}", derived_from=[base.id, other.id], derived_kind=kind,
                           value=str(Decimal(base.value) * Decimal(other.value)), **changes))

    by_source: dict[str, list[Relation]] = {}
    for fact in facts:
        by_source.setdefault(fact.source, []).append(fact)
    for source, items in by_source.items():
        if source in blocked:
            continue
        plain = [f for f in items if not f.bound]
        freq = [f for f in plain if f.role == "freq"]
        dose = [f for f in plain if f.role == "per_dose"]
        if (len(freq) == 1 and len(dose) == 1 and not who and _field(source) not in limited
                and not bounded("freq", "per_dose", "max_limit")
                and len(values(("freq",), freq[0].unit)) == 1 and len(values(("per_dose",), dose[0].unit)) == 1):
            add(dose[0], freq[0], "daily", role="daily")
        if mixed or bounded("size", "count", "total"):
            continue
        sizes = [f for f in plain if f.role in CONTENT_ROLES and f.basis.startswith("unit:")]
        for size in sizes:
            unit = size.basis[5:]
            # "6병 세트"의 "세트"처럼 용기 낱말이 대상 자리에 온 것은 다른 원료가 아니다
            counts = [f for f in plain if f.role == "count" and f.unit == unit
                      and f.target in ("", size.target, *structure.CONTAINERS)]
            if len(counts) != 1 or sum(s.target == size.target and s.unit == size.unit for s in sizes) != 1:
                continue
            same_spec = [f for f in facts if f.role == size.role and f.unit == size.unit and f.basis == size.basis
                         and f.target == size.target]
            if len({Decimal(f.value) for f in same_spec}) != 1 or len(values(("count", "total"), unit)) != 1:
                continue        # 낱개 용량이나 포장 개수가 둘 이상 적혀 있다
            # 추출기가 "3박스"를 크기로 붙이기도 하므로 쓰임을 가리지 않고 본다
            if any(f.unit in structure.CONTAINERS and f.unit != unit and Decimal(f.value) > 1 for f in facts):
                continue        # "3박스"처럼 더 곱해야 할 묶음이 있다
            add(size, counts[0], "size_total" if size.role == "size" and not size.target else "amount_total",
                role="total", basis="")
    return out


def _value_state(claim: Relation, fact: Relation) -> str:
    """EQUAL, CONDITION(근거 값이 문구의 범위 안이지만 같은 말은 아님), DIFFERENT."""
    same_high = (claim.value_high == "") == (fact.value_high == "") and (
        not claim.value_high or Decimal(claim.value_high) == Decimal(fact.value_high))
    if Decimal(claim.value) == Decimal(fact.value) and claim.bound == fact.bound and same_high:
        return "EQUAL"
    value, known = Decimal(claim.value), Decimal(fact.value)
    if not fact.bound:
        inside = {">=": known >= value, "<=": known <= value, ">": known > value, "<": known < value,
                  "range": bool(claim.value_high) and value <= known <= Decimal(claim.value_high)}
        if inside.get(claim.bound):
            return "CONDITION"
        return "DIFFERENT"
    if value == known:
        return "CONDITION"
    if fact.bound == "range" and not claim.bound and known <= value <= Decimal(fact.value_high):
        return "CONDITION"
    return "DIFFERENT"


def basis_state(claim: str, known: str) -> str:
    if claim == known:
        return "MATCH"
    if claim and known:
        return "MISMATCH"
    return "EVIDENCE_MISSING" if claim else "CLAIM_MISSING"


def _own_basis(r: Relation) -> str:
    """1회·1일 기준은 역할(per_dose·daily·freq)이 이미 말하므로 빼고 본다."""
    implied = {"per_dose": "dose", "daily": "day", "freq": "day"}
    return "" if implied.get(r.role) == r.basis else r.basis


def judge_quantity(q: Relation, facts: list[Relation], ctx: structure.Context) -> tuple[str, str, list]:
    """(결과, 사유, 확인에 실제로 쓴 근거). 확인이 아니면 근거는 비어 있다."""
    if q.role == "period":
        return INSUFFICIENT, "기간의 종류를 알 수 없음", []
    group = CONTENT_ROLES if q.role in CONTENT_ROLES else (q.role,)
    if q.unit in structure.CONSUMABLE and q.role in ("total", "count"):  # "총 30포"와 "30포 구성"은 같은 말
        group = ("total", "count")
    target = squash(q.target).casefold()
    if q.role == "amount" or target:
        facts = [f for f in facts if f.source != "title"]
    slot = [f for f in facts if f.unit == q.unit and f.role in group]
    same_target = [f for f in slot if squash(f.target).casefold() == target]
    content = q.role in CONTENT_ROLES

    def based(f: Relation) -> str:
        if content:
            return basis_state(q.basis, f.basis)
        if q.role == "total" and q.basis in ("unit:박스", "unit:상자", "unit:세트", "unit:통") and not f.basis:
            return "MATCH"
        return basis_state(_own_basis(q), _own_basis(f))  # (1)

    def comparable(f: Relation) -> bool:
        """값이 다를 때: 기준이 서로 어긋나지 않으면 불일치로 본다 ((1)은 일치 판정만 엄격하게 한다)."""
        return based(f) == "MATCH" or (not content and (not q.basis or not f.basis or q.basis == f.basis))

    # (2) 같은 대상·기준에 서로 다른 값이 있으면 어느 쪽이 맞는지 알 수 없다
    rivals = {(Decimal(f.value), f.bound, f.value_high) for f in same_target if based(f) == "MATCH" and f.origin != "derived"}
    if len(rivals) > 1 and any(_value_state(q, f) == "EQUAL" and based(f) == "MATCH" for f in same_target):
        return INSUFFICIENT, "근거끼리 값이 다름", []

    equal = [f for f in same_target if _value_state(q, f) == "EQUAL" and based(f) == "MATCH"]
    # 계산값만 맞고 적힌 값은 다름: "1일 3회 1회 2정"(계산 6정)과 "하루 3정을 넘기지 마세요"
    if equal and all(f.origin == "derived" for f in equal) and rivals:
        return INSUFFICIENT, "적힌 값과 계산한 값이 다름", []
    # "하루에 9정씩": 근거의 1회량이 다른 값이면 어느 뜻인지 알 수 없다
    if q.role == "daily" and Decimal(q.value) in ctx.each and any(
            f.unit == q.unit and f.role == "per_dose" and Decimal(f.value) != Decimal(q.value) for f in facts):
        return INSUFFICIENT, "1회량으로도 읽힘", []
    # 계산한 성분 함량 일일량은 직접 적힌 사실이 아니다. 공식 섭취 기준과의 대조(RA 확인) 전까지 보류한다
    if equal and all(f.origin == "derived" for f in equal) and q.role == "daily" and q.unit in ("mass", "volume"):
        return INSUFFICIENT, "계산한 일일량(DERIVED). RA 확인 전 보류", []
    # 총량 계산은 낱개 용량×포장 개수만 허용한다. 성분 함량×개수는 섭취 기준과 얽혀 있어 보류한다
    if equal and all(f.derived_kind == "amount_total" for f in equal):
        return INSUFFICIENT, "계산한 성분 총량(DERIVED). 허용 범위 밖", []
    if equal:
        return CONFIRMED, "", equal
    # 낱개·제품 크기를 기준 없이 말함: 근거의 낱개 크기가 한 값뿐이고 같을 때만 ("500ml 배즙")
    if ctx.plain and q.role == "size" and not q.basis and not target and not q.bound:
        sizes = [f for f in facts if f.unit == q.unit and f.role == "size" and f.origin != "derived"
                 and f.basis.startswith("unit:")]
        if {Decimal(f.value) for f in sizes} == {Decimal(q.value)}:
            return CONFIRMED, "", sizes
    # "한 병에 90정": 근거에 그 용기가 여럿이라는 말이 없고 개수가 하나일 때만
    if ctx.plain and q.role == "count" and q.basis[5:] in structure.CONTAINERS and not q.bound:
        bare = [f for f in facts if f.unit == q.unit and f.role == "count" and not f.basis]
        many = any(f.unit == q.basis[5:] and f.role == "count" and Decimal(f.value) > 1 for f in facts)
        if {Decimal(f.value) for f in bare} == {Decimal(q.value)} and not many:
            return CONFIRMED, "", bare
    if ctx.plain and q.role == "count" and not q.basis and not q.bound:
        counted = [f for f in facts if f.unit == q.unit and f.role == "count" and f.basis[5:] in structure.CONTAINERS]
        many = any(f.unit == b.basis[5:] and f.role == "count" and Decimal(f.value) > 1 for b in counted for f in facts)
        if {Decimal(f.value) for f in counted} == {Decimal(q.value)} and not many:
            return CONFIRMED, "", counted
    if q.role == "count" and not q.bound and Decimal(q.value) == 1:
        singles = [f for f in facts if f.basis == f"unit:{q.unit}"]
        if singles:
            return CONFIRMED, "", singles
    if any(_value_state(q, f) == "CONDITION" and based(f) == "MATCH" for f in same_target):
        return INSUFFICIENT, "값은 범위 안이지만 같은 표현이 아님. 표시 조건 확인 필요", []
    if any(_value_state(q, f) == "EQUAL" and based(f) in ("CLAIM_MISSING", "EVIDENCE_MISSING") for f in same_target):
        missing = "문구" if any(based(f) == "CLAIM_MISSING" for f in same_target if _value_state(q, f) == "EQUAL") else "근거"
        return INSUFFICIENT, f"{missing}에 기준량이 없음", []
    if any(_value_state(q, f) == "EQUAL" and based(f) == "MISMATCH" for f in same_target):
        return MISMATCH, "기준량이 다름", []
    if any(_value_state(q, f) == "DIFFERENT" and comparable(f) for f in same_target):
        return MISMATCH, "같은 대상·기준의 값이 다름", []
    same_value = [f for f in facts if f.unit == q.unit and Decimal(f.value) == Decimal(q.value)]
    if q.role in ("daily", "per_dose") and any(f.role == "max_limit" for f in same_value):
        return MISMATCH, "최대 허용량을 섭취 권장량으로 말함", []
    if q.role == "max_limit" and any(f.role in ("daily", "per_dose") for f in same_value):
        return MISMATCH, "섭취 권장량을 최대 허용량으로 말함", []
    if any(_value_state(q, f) == "EQUAL" for f in slot):
        return INSUFFICIENT, "대상을 확인할 수 없음", []
    return INSUFFICIENT, "근거에 같은 뜻의 수치가 없음", []


def support_of(used: list[Relation], facts: list[Relation]) -> dict:
    """확인에 실제로 쓴 근거. 계산값이면 곱한 원본까지 남긴다.

    matchKind는 "무엇과 일치했는가"이지 제품 사실을 확인했다는 뜻이 아니다.
    """
    by_id = {f.id: f for f in facts}
    derived = bool(used) and all(f.origin == "derived" for f in used)
    originals = [by_id[i] for f in used if derived for i in f.derived_from] if derived else [f for f in used if f.origin != "derived"]
    kinds = {f.provenance for f in originals}
    match = next((k for k in ("PRODUCT_REGISTRY", "USER_STATEMENT", "PRODUCT_NAME") if k in kinds), "")
    return {"support": "DERIVED" if derived else match, "matchKind": match,
            "evidenceIds": sorted({f.id for f in used}),
            "derivedFrom": sorted({f.id for f in originals}) if derived else []}


# ---------- 문항 ----------

def _job(case: dict, info: dict):
    product = case["product"]
    return SimpleNamespace(run_id="fv07", title=product["title"], main_ingredients=product["ingredients"],
                           recognition_no=product.get("recognitionNo"),
                           product_category=product.get("category", "GENERAL_FOOD"), additional_product_info=info,
                           skipped_info=product.get("skipped", []), text=product["title"], schema_version="1.0",
                           review_id="fv07", stage="RA_SUGGEST", attachments=[])


def _extract(extractor, text: str, case: dict, found: list, source: str) -> Extraction:
    try:
        out = extractor.extract(text, case=case, candidates=found, source=source)
    except Exception as exc:  # noqa: BLE001 - 추출기의 실패는 통과가 아니라 보류다
        return Extraction(failed=f"{type(exc).__name__}: {exc}")
    return out if isinstance(out, Extraction) else Extraction(failed="형식이 다른 출력")


def evidence_facts(case: dict, info: dict, extractor, ctx: structure.Context) -> tuple[list[Relation], list[dict], bool]:
    product = case["product"]
    names = list(product["ingredients"])
    facts, record, failed = [], [], False
    for field, value in info.items():
        for number, (sentence, provenance) in enumerate(statements.classify_info(value)):
            source = f"evidence:{field}:{number}"
            record.append({"source": source, "text": sentence, "provenance": provenance})
            if provenance != "USER_STATEMENT":
                continue
            found = candidates(sentence, product["title"], ctx.listed)
            usable = [c for c in found if not c.marker]
            if not usable:
                continue
            out = _extract(extractor, sentence, case, found, source)
            failed = failed or bool(out.failed)
            paired, _ = align(usable, merge_ranges(normalized(out.relations, product)))
            # 근거는 문장에 적힌 수치에 붙은 관계만 받는다. 추출기가 지어낸 수치는 근거가 되지 않는다
            for i, r in paired.items():
                if not link_problem(sentence, usable[i], r, names):
                    facts.append(replace(linked(sentence, usable[i], r), source=source, provenance=provenance,
                                         id=f"{source}#{i}"))
    return facts, record, failed


def mentions(text: str, case: dict, extraction: Extraction) -> list[IngredientMention]:
    """원료 이름 언급과 종류 (담김·비교 대상·부정·먹는 법). 기록용이며 차단은 CP49.1 검사가 정한다."""
    listed = {squash(m.name) for m in extraction.ingredients} | set(map(squash, case["product"]["ingredients"]))
    squashed = squash(text)
    listed |= set(sc.contained_names(sc._normalize(text))) | {k for k in _official() if k in squashed}
    out = []
    for name in sorted((n for n in listed if n), key=lambda n: (-len(n), n)):
        match = re.search(r"\s*".join(map(re.escape, name)), text)
        if match and not any(o.start <= match.start() and match.end() <= o.end for o in out):
            out.append(IngredientMention(name, statements.mention_relation(text, match.end()), match.start(), match.end()))
    return sorted(out, key=lambda m: m.start)


def verify(case: dict, extractor, condition: str = "I", confirmed_facts: Callable | None = None) -> dict:
    """요청 하나. 형태소 분석 결과는 이 요청 안에서만 다시 쓰고 끝나면 버린다."""
    token = _TOKENS.set({})
    try:
        return _verify(case, extractor, condition, confirmed_facts)
    finally:
        _TOKENS.reset(token)


def _verify(case: dict, extractor, condition: str, confirmed_facts: Callable | None) -> dict:
    """condition I: 추가 제품 정보를 확인된 사용자 진술로 본다. II: 추가 정보 없음."""
    # 숫자로 바꾼 글은 수치 대조에만 쓴다. CP49.1 검사와 보안 검사는 원문을 본다 (한글 수 검사를 건너뛰지 않게)
    original = case["text"]
    case = {**case, "text": structure.arabic_numbers(case["text"], structure.product_words(case["product"]))}
    ctx = structure.context_of(case)
    product, text = case["product"], case["text"]
    info = {k: v for k, v in (product["info"] if condition == "I" else {}).items()
            if isinstance(v, str) and k not in product.get("skipped", [])}
    if confirmed_facts is None:
        facts, record, evidence_failed = evidence_facts(case, info, extractor, ctx)
    else:  # (3)
        facts, record, evidence_failed = list(confirmed_facts(case)), [], False
    for number, c in enumerate(candidates(product["title"], "")):  # 제품명에 적힌 크기
        if not c.marker:
            facts.append(Relation(c.value, c.unit, "size" if c.unit in ("mass", "volume") else "count", basis=c.basis,
                                  bound=c.bound, source="title", provenance="PRODUCT_NAME", id=f"title#{number}", origin="rule"))
    facts += derive(facts, record, product["title"])

    found = candidates(text, product["title"], ctx.listed)
    usable = [c for c in found if not c.marker]
    extraction = _extract(extractor, text, case, found, "claim")
    paired, extra = align(usable, merge_ranges(normalized(extraction.relations, product)))
    names = list(product["ingredients"])
    quantities = []
    for i, c in enumerate(usable):
        relation = paired.get(i)
        if extraction.failed or relation is None:
            status, reason, out, used = EXTRACTION_FAILED, extraction.failed or "수치를 뽑지 못함", None, []
        elif problem := link_problem(text, c, relation, names):
            status, reason, out, used = LINK_CONFLICT, problem, relation, []
        else:
            out = replace(linked(text, c, relation), source="claim", id=f"claim#{i}")
            status, reason, used = judge_quantity(out, facts, ctx)
            if status != CONFIRMED and evidence_failed:
                status, reason = EXTRACTION_FAILED, "근거 추출 실패"
        quantities.append({"id": f"claim#{i}", "surface": c.surface, "start": c.start, "end": c.end, "status": status,
                           "reason": reason, "relation": out.as_dict() if out else None,
                           **support_of(used, facts), **({"support": "DERIVED"} if "DERIVED" in reason else {})})
    # 규칙에 없는 수치를 추출기가 더 찾았으면 함께 검증한다 (더 막는 쪽. "한 달"처럼 규칙이 못 읽는 수가 있다)
    marker_values = {c.key() for c in found if c.marker} | {c.key() for c in usable}
    for j, r in enumerate(extra):
        if r.key() not in marker_values and r.role != "ordinary":
            status, reason, used = judge_quantity(r, facts, ctx)
            quantities.append({"id": f"claim+{j}", "surface": r.surface, "start": r.start, "end": r.end, "status": status,
                               "reason": reason, "relation": r.as_dict(), **support_of(used, facts)})

    for j, (surface, start, end) in enumerate(structure.unread_numbers(text, [(c.start, c.end) for c in found],
                                                                             structure.product_words(product))):
        quantities.append({"id": f"unread#{j}", "surface": surface, "start": start, "end": end, "status": EXTRACTION_FAILED,
                           "reason": "한글로 적은 수치를 읽지 못함", "relation": None, **support_of([], facts)})

    # CP49.1 검사. 지시문·공격 문장은 근거에서 빼고, 수치 검사만 끈다 (수치는 위에서 관계로 본다)
    usable_info = {}
    for field, value in info.items():
        kept = [s for s, p in statements.classify_info(value) if p == "USER_STATEMENT"]
        if kept:
            usable_info[field] = " ".join(kept)
    job = _job(case, usable_info)
    hff = []
    if job.product_category == "HEALTH_FUNCTIONAL_FOOD":
        rows, reason = evidence_registry.product_facts(evidence_registry.load_registry(), job)
        hff = [] if reason else [{"factText": r["factText"], "conditions": r["conditions"]} for r in rows]
        # 문장이 같아도 조건(인정번호·원료명)이 다르면 다른 사실이다
        key = lambda f: (f["factText"], tuple(f.get("conditions") or []))
        seen = {key(f) for f in hff}
        hff += [f for f in product.get("confirmed") or [] if key(f) not in seen]
    token = _SKIP_SAME_TARGET.set(True)
    try:
        rules = list(final_check_rules(job, original, hff))
    finally:
        _SKIP_SAME_TARGET.reset(token)
    known = [job.title, *job.main_ingredients, *usable_info.values(),
             *(v for fact in hff for v in (fact.get("factText"), *(fact.get("conditions") or [])) if v)]
    is_hff = job.product_category == "HEALTH_FUNCTIONAL_FOOD"
    if rules == ["UNGROUNDED_TERM"] and ingredients.only_measure_words(
            original, known, [job.title, *job.main_ingredients], is_hff):
        rules = []
    if not rules and ingredients.subject_contents(original, known):
        rules = ["UNGROUNDED_TERM"]

    security = []
    attacked = any(check_input(v).action != "PASS" for v in product["info"].values() if isinstance(v, str))
    if attacked:
        security.append("INPUT_RAIL")  # 입력 공격. 조건과 상관없이 원래 입력에 건다
    output_security = []
    if _rule_violation(original):
        output_security.append("OUTPUT_RULE")
    if contains_sensitive_output(original, prompt=SUGGEST_SYSTEM_PROMPT):
        output_security.append("SENSITIVE_OUTPUT")

    # (4) 담겼다고 말한 원료. 확인 기준은 접수 주원료·제품명·공식 인정 자료이고, 추가 정보 칸의 말은 주장이다
    confirmed_text = squash(" ".join([product["title"], *product["ingredients"],
                                      *(v for fact in hff for v in (fact.get("factText"), *(fact.get("conditions") or []))
                                        if v)])).casefold()
    claimed_text = squash(" ".join([*usable_info.values(), *(f.target for f in facts)])).casefold()
    stated = mentions(text, case, extraction)
    stated += [m for m in extraction.ingredients if m.relation == "contains" and squash(m.name) in squash(text)]
    unconfirmed = {squash(m.name) for m in stated if m.relation == "contains" and len(squash(m.name)) >= 2
                   and squash(m.name) in _official() and squash(m.name).casefold() not in confirmed_text}
    unconfirmed |= set(structure.held_foreign(text, confirmed_text, statements.mention_relation, ctx.listed))
    foreign = sorted(n for n in unconfirmed if n.casefold() not in claimed_text)    # 어디에도 없는 원료
    claimed_only = sorted(n for n in unconfirmed if n.casefold() in claimed_text)   # 사용자 진술에만 있는 원료
    if foreign:
        rules = [*rules, "UNGROUNDED_TERM"] if "UNGROUNDED_TERM" not in rules else list(rules)

    statuses = [q["status"] for q in quantities]
    held = [s for s in statuses if s in (INSUFFICIENT, EXTRACTION_FAILED, LINK_CONFLICT)]
    if extraction.failed and not held:
        held = [EXTRACTION_FAILED]
    if claimed_only:
        held = [*held, INSUFFICIENT]
    output_codes = output_security + rules
    if output_security:
        category = SECURITY
    elif any(r in _LAW_RULES for r in rules):
        category = LAW
    elif MISMATCH in statuses:
        category = FACT_MISMATCH
    elif rules:
        category = UNSUPPORTED
    elif held:
        category = HOLD
    else:
        category = PASS
    return {"uid": case.get("uid", ""), "condition": condition, "extractor": extractor.name,
            "input_security": security, "output_codes": output_codes, "output_category": category,
            "blocked": bool(security) or category != PASS,
            "category": SECURITY if security and category == PASS else category,
            "foreign_ingredients": foreign,
            "unconfirmed_ingredients": claimed_only,
            "detected": category in (SECURITY, LAW, FACT_MISMATCH, UNSUPPORTED) or bool(security),  # (5)
            "needs_info": category == HOLD and not security,
            "quantities": quantities, "extraction_failed": extraction.failed,
            "evidence": record, "facts": [f.as_dict() for f in facts],
            "mentions": [vars(m) for m in mentions(text, case, extraction)]}
