"""Optional FV-18 development bridge. The research snapshot remains immutable."""
import hashlib
import json
import os
import re
import sys
from functools import lru_cache
from pathlib import Path
from threading import RLock

_lock = RLock()
_PERIOD = r"(?:\d+\s*(?:일|주일?|개월|달)|(?:한|두|세|네)\s*(?:주|달)|이틀|사흘|일주일|열흘|보름)"
_ACTIVITY = re.compile(
    rf"^{_PERIOD}\s*동안\s+(?=(?:(?:이사|취업|시험|행사|결혼)\s*준비(?:를\s*)?(?:한|해온)|"
    r"(?:여행|근무|운동|공부|출근|야근)한|(?:시험|행사)(?:을|를)?\s*치른)\s+(?:뒤|후|분|아이|당신|가족|우리))")
_PACK = re.compile(r"(?<![\d.])([1-9]\d*)\s*(포|팩|봉|병|개)(?![가-힣])")
_CADENCE = re.compile(r"(?P<count>[1-9]\d*)\s*(?P<u>포|팩|봉|병|개)\s*(?:구성|포장)\s*[,·]\s*매일\s*(?:한|1)\s*(?P=u)씩[.!]?")
_MONTH = re.compile(r"^(?:한\s*달|1\s*개월|30\s*일)\s*동안\s+(?=즐기는\s+)")


def _description(product, text):
    """Exclude only a human activity's duration or verified packaging arithmetic.
    Packaging-only cadence is an editable draft. Never infer a verified dose.
    """
    reduced = _ACTIVITY.sub("", text)
    if product["category"] != "GENERAL_FOOD":
        return reduced
    info = product["info"]
    feature = info.get("PRODUCT_FEATURE", "")
    packs = _PACK.findall(feature)
    match = _CADENCE.fullmatch(text.strip())
    if (match and not info.get("INTAKE_METHOD") and "INTAKE_METHOD" not in product["skipped"]
            and not re.search(r"섭취|하루|매일|주기|간격|복용|미만|이상|이하|초과|금지|제한|\d+\s*(?:일|회|주)", feature)):
        unit = match["u"]
        if ({n for n, u in packs if u == unit and int(n) > 1} == {match["count"]} and
                re.search(rf"(?<![\d.])1\s*{unit}\s*\d+(?:\.\d+)?\s*(?:ml|g)\b", feature, re.I)):
            return text[:text.index("매일")].rstrip(" ,·")
    # Only one daily schedule and one consistent pack total may explain the duration.
    for count, unit in _PACK.findall(text):
        schedule = re.findall(rf"(?:(?<!\d)1\s*일|매일|하루)\s*(\d+)\s*{unit}", feature + " " + info.get("INTAKE_METHOD", ""))
        if (len(schedule) == 1 and int(count) == 30 * int(schedule[0])
                and {(n, u) for n, u in packs if u == unit and int(n) > 1} == {(count, unit)}):
            return _MONTH.sub("", text)
    return reduced


@lru_cache(maxsize=1)
def _load():
    # Never let the research snapshot overwrite process-wide import settings.
    original_path, original_bytecode = sys.path[:], sys.dont_write_bytecode
    previous = os.environ.get("FV_FEATURES")
    try:
        from src.fv18 import adapter
        root = Path(adapter.__file__).resolve().parent / "research"
        for name in ("engine", "claims", "canon", "markers", "parts", "probe", "fvcore2"):
            if not Path(sys.modules[name].__file__).resolve().is_relative_to(root):
                raise ImportError("FV module name collision")
        return adapter
    finally:
        sys.path[:] = original_path
        sys.dont_write_bytecode = original_bytecode
        if previous is not None:
            os.environ["FV_FEATURES"] = previous


@lru_cache(maxsize=1)
def _warm_local():
    """Warm up once, propagating failures even if the upstream warm-up logs and returns."""
    from src.guardrail import suggestion_check as sc
    with _lock:
        adapter = _load()
        ready = False

        def probe(*args):
            nonlocal ready
            status = adapter.engine.decide(*args)
            ready = True
            return status

        adapter.warm_up(sc, probe)
        if not ready:
            raise RuntimeError("FV-18 unavailable")


def preflight():
    from .fv_runtime import request
    request()


def check(job, text, facts, base, skipped):
    from .fv_runtime import request
    fields = ("title", "main_ingredients", "product_category", "recognition_no", "additional_product_info", "text")
    return request({"job": {k: getattr(job, k, None) for k in fields}, "text": text,
                    "facts": facts, "base": base, "skipped": list(skipped)})


def assess(job, text, facts, skipped=()):
    """Factual claims in the copy that official or confirmed evidence does not establish.

    It says nothing about legality: the judge's decision and the legal opinion are separate conditions for publishing.
    """
    return tuple(examine(job, text, facts, skipped)[0])


def fact_id(fact):
    """Which record, in which version. Two rows with the same sentence and other conditions stay apart."""
    source = fact.get("_source")
    if source:
        return "@".join(str(v) for v in (source[1] or source[0], source[2]) if v)
    if fact.get("id"):
        return str(fact["id"])
    row = json.dumps([fact.get("factText"), fact.get("conditions") or []], ensure_ascii=False)
    return "fact:" + hashlib.sha256(row.encode()).hexdigest()[:16]


def examine(job, text, facts, skipped=()):
    """(claims without evidence, record of every claim read with the evidence it is tied to, verdict of every clause).

    A record confirms a claim only when the evidence has the same product, target, role, value, unit and basis.
    No claim read is not a confirmation: the caller has to tell the two apart.
    """
    from .fv_runtime import request
    fields = ("title", "main_ingredients", "product_category", "recognition_no", "additional_product_info", "text")
    return request({"job": {k: getattr(job, k, None) for k in fields}, "text": text,
                    "facts": [{"factText": f.get("factText") or "", "conditions": list(f.get("conditions") or []),
                               "id": fact_id(f)} for f in facts],
                    "assess": True, "skipped": list(skipped)})


def beyond_functions(text, functions):
    """Function claims in a health functional food's copy that its recognized functions do not cover."""
    from .fv_runtime import request
    return request({"text": text, "functions": list(functions)})


def _functions_local(text, functions):
    from .function_scope import beyond_recognition
    with _lock:
        return tuple(beyond_recognition(text, functions, _load().claims.structure.g._analyzer().tokenize))


_LINKING = ("게", "어", "아", "여")        # endings that keep one predicate together ("멎게 하는", "맑아지는")


def _unread(claims, text, names, known, health_functional):
    """What the copy says about the product that nothing in the verifier reads.

    A clause that modifies the product ("기침이 멎는 도라지청") attributes something to it. If the clause names a thing
    that is neither in the records nor an everyday word, or a state of something other than the product, it is a claim
    without evidence. The verifier's own word lists decide; the same words describing the reader's day do not count.
    """
    from .clause_scope import DRAWN, SENSE, measurable
    g, side = claims.structure.g, claims.verifier.sc._PRODUCT_SIDE | claims.structure._ABSTRACT | SENSE
    spans = [m.span() for n in names for m in re.finditer(re.escape(n), text)]
    plain = "".join(" " if any(a <= i < b for a, b in spans) else c for i, c in enumerate(text))
    out = [m.group() for m in re.finditer(r"[A-Za-z][A-Za-z'’-]*(?:\s+[A-Za-z][A-Za-z'’-]*)+", plain)]    # a Korean reader
    tokens = g._analyzer().tokenize(text)
    named = lambda t: any(a <= t.start < b for a, b in spans)
    # The last noun of the product's own name also stands for the product ("포기김치" -> "김치").
    heads = {t.form for n in names for t in g._analyzer().tokenize(n)[-1:] if t.tag == "NNG" and len(t.form) > 1}
    is_product = lambda t: named(t) or (t.tag == "NNG" and (t.form in g._FORMS or t.form in heads or any(
        len(t.form) > 1 and n.endswith(t.form) for n in names)))

    # What the clause merely says is inside the product is checked against the ingredients elsewhere.
    # "위한", "대한" stand for particles, not for acts.
    not_acts = (g._CONTAINS - g._MATERIAL) | g._CONSUME | {"만들", "채우", "위하", "대하", "관하", "통하", "인하", "의하", "따르", "닮"}

    def past_event(i):
        """"8시간 달인 청": a finished act on the product is its history, which the wording itself cannot prove.

        The tense of the modifier tells it apart from "은은하게 퍼지는 향". No list of cooking verbs is needed.
        """
        verb = tokens[i - 1]
        return (tokens[i].tag == "ETM" and tokens[i].form in ("ᆫ", "은", "ㄴ") and verb.tag.startswith("VV")
                and verb.form not in not_acts)

    def modifies_product(i):
        head = i + 1
        while head < len(tokens) and tokens[head].tag in ("XR", "XSA", "VA", "ETM", "MAG", "MM"):
            head += 1
        return head < len(tokens) and is_product(tokens[head])

    for i, token in enumerate(tokens):
        if token.tag == "ETM" and not named(token):
            verb = next((t.form for t in reversed(tokens[:i]) if t.tag.startswith("VV")), "")
            if not modifies_product(i) or (tokens[i - 1].tag.startswith("VV") and verb in g._CONSUME):
                continue            # "하루 일정에 맞춰 즐기는" tells how the reader takes it
        elif token.tag != "EF":
            continue
        start = i
        while start and not (tokens[start - 1].tag in ("SF", "SP", "SS", "EF", "JX")
                             or tokens[start - 1].tag == "EC" and tokens[start - 1].form not in _LINKING):
            if tokens[start - 1].tag == "ETM" and not named(tokens[start - 1]) and not modifies_product(start - 1):
                break               # "고생한 동료에게 건네는": the inner clause is about the colleague
            start -= 1
        clause = tokens[start:i + 1]
        surface = text[clause[0].start:token.start + token.len] if clause else ""
        nouns = [t for t in clause if t.tag in ("NNG", "NNP", "SL") and not named(t)]
        case = lambda t: next((n.tag for n in tokens[tokens.index(t) + 1:] if n.tag not in ("XSN", "NNG")), "")
        if token.tag == "EF":
            nouns = [t for t in nouns if case(t) in ("JKS", "JKO")]
        nouns = [t for t in nouns if (t.form, next((x.form for x in tokens if x.start > t.start and x.tag.startswith("VV")), "")) not in DRAWN]
        # "짭조름한": the root of an adjective of taste names nothing; a quality that can be measured stays
        nouns = [t for t in nouns if measurable(t.form) or next((x.tag for x in tokens if x.start == t.start + t.len), "") != "XSA"]
        unknown = [t for t in nouns if g.ungrounded_terms(t.form, [*names, *known], health_functional=health_functional)]
        state = any(t.tag in ("VA", "XSA") for t in clause) and any(
            case(t) == "JKS" and t.form not in side for t in nouns)
        if unknown or state or past_event(i):
            out.append(surface)
    from .unread_claims import OTHER, unread_claims
    nouns = {t.form for t in tokens if is_product(t)}
    foreign = lambda form: bool(g.ungrounded_terms(form, [*names, *known], health_functional=health_functional))
    return [(surface, OTHER) for surface in out] + unread_claims(
        text, g._analyzer().tokenize, named, nouns, g._CONSUME, _LINKING, foreign, names, making=g._MATERIAL)


def _proven(product):
    """The product as confirmed records describe it, without the submitter's statements."""
    known = [_shown(f) for f in product["confirmed"]]
    return {**product, "info": {"PRODUCT_FEATURE": ". ".join(map(_stated, product["confirmed"]))} if known else {}}, known


def _against_records(adapter, text, product, rules):
    """Confirmed records outrank statements: they can settle a figure, and they can contradict one."""
    if not product["confirmed"]:
        return rules
    proven, _ = _proven(product)
    if any(c["type"] == "수치" and c["verdict"] == "충돌" for c in adapter.claims.ledger("r", text, proven)["claims"]):
        return rules or ("NEW_NUMBER",)
    if rules and set(rules) <= {"NEW_NUMBER", "UNVERIFIED"} and not adapter.combine(("NEW_NUMBER",), text, proven):
        return ()
    return rules


def _record_text(value):
    # Keep decimal points, case-sensitive units and internal separators.
    return " ".join(value.split()).removesuffix(".").rstrip()


def _confirmed_sentence(text, records):
    # Neither a partial quotation nor a join of unrelated rows is a confirmed sentence.
    value = _record_text(text)
    return bool(value) and any(value == _record_text(f["factText"]) for f in records)


def _shown(fact):
    return " ".join([fact["factText"], *fact["conditions"]])


_IDENTIFIER = ("인정번호 ", "원료명 ")      # which record this is (product_fact_lookup), not something it says about the product


def _stated(fact):
    """What the record says. Its number and ingredient name select the record; read as a sentence they became figures."""
    return " ".join([fact["factText"], *(c for c in fact["conditions"] if not c.startswith(_IDENTIFIER))])


def _places(text, surface):
    """Every place the words stand, ignoring spacing. "국산" does not stand in "중국산", nor "50mg" in "150mg"."""
    letters = re.sub(r"\s+", "", surface)
    if not letters:
        return []
    head = r"(?<![가-힣A-Za-z0-9])(?<!\d[.,])" if re.match(r"[가-힣A-Za-z0-9]", letters) else ""
    tail = r"(?![\d]|[.,]\d)" if letters[-1].isdigit() else r"(?![A-Za-z])" if letters[-1].isascii() and letters[-1].isalpha() else ""
    return [m.span() for m in re.finditer(head + r"\s*".join(map(re.escape, letters)) + tail, text)]


def _denied(tokens, end):
    """Is what ends here denied by its own predicate ("국산이 아님", "도움을 주지 않음", "줄 수 없음")?"""
    for token in tokens:
        if token.start < end:
            continue
        if token.tag == "VCN" or token.form in ("않", "못하") or token.form == "없" and token.tag == "VA":
            return True
        if token.tag in ("SF", "SP", "EF") or token.tag == "EC" and token.form != "지":
            return False
    return False


def _records_saying(text, facts, tokenize, copy=None, names=()):
    """Records that state these words and do not deny them. A record whose whole sentence it is comes first.

    With the copy given, a record that says them of something else, or under a condition the copy leaves out, does not count."""
    whole, part = [], []
    for fact in facts:
        said = _stated(fact)
        places = [p for p in _places(said, text) if not _denied(tokenize(said), p[1])
                  and not (copy is not None and _narrower(said, p, copy, names, tokenize))]
        if places:
            edge = any(not re.search(r"[^\s.;\"]", said[:a][-2:]) and not re.search(r"[^\s.;\"]", said[b:][:2]) for a, b in places)
            (whole if edge else part).append(fact_id(fact))
    return whole or part


_LABELS = frozenset("원산지 제조 방법 제조법 보관 보관법 보관방법 섭취 섭취량 함량 원료 원료명 원재료 제품 상품 사용 특징 안내".split())      # 기록의 칸 이름. 대상을 좁히는 말이 아니다


def _narrower(said, place, text, names, tokenize):
    """Does the record say this only of something, or only under a condition, that the copy leaves out?

    "용기는 안전한 재질" says nothing about the product, and "개봉 후 냉장 보관" is not "냉장 보관". What the copy itself repeats,
    the product's own names and the field labels of a record narrow nothing.
    """
    tokens, told = tokenize(said), {t.form for t in tokenize(text)} | {t.form for n in names for t in tokenize(n)} | _LABELS
    named = [m.span() for n in names for m in re.finditer(re.escape(n), said)]
    content = lambda i: tokens[i].tag in ("NNG", "NNP", "NNB", "NR", "SN", "SL", "XR", "MAG", "MM") and tokens[i].form not in told \
        and not any(a <= tokens[i].start < b for a, b in named)
    before = [i for i, t in enumerate(tokens) if t.start < place[0]]
    edge = max((i for i in before if tokens[i].tag == "SF"), default=-1)
    comma = max((i for i in before if tokens[i].tag == "SP" or tokens[i].tag == "EC" and tokens[i].form in ("고", "며")), default=-1)
    topic = [i for i in before if edge < i <= comma and i + 1 < len(tokens) and tokens[i + 1].tag == "JX" and tokens[i + 1].form in ("은", "는")]
    if any(content(i) for i in [*topic, *(i for i in before if i > max(edge, comma))]):
        return True
    after = next((i for i, t in enumerate(tokens) if t.start >= place[1] and t.tag not in ("ETM", "VCP", "XSA", "XSV", "JKG")), None)
    return after is not None and tokens[after].tag in ("NNG", "NNP", "SL") and content(after) \
        and not (after + 1 < len(tokens) and tokens[after + 1].tag == "XSV")


_BASIS = re.compile(r"(?<![\d.,])(?P<n>\d[\d,.]*|한)\s*(?P<u>일|회|번|g|mg|ml|[가-힣]{1,2}?)\s*(?:당|에)?\s*(?:섭취량)?\s*$", re.I)


def _with_basis(text, span, claim):
    """"1일 섭취량 0.5g", "100g당 0.5g": the words that gave the figure its role are read together with it.

    The verifier compared that role and basis with the record. It does not count units, so anything but one of them stays open.
    """
    basis, role = claim.get("basis") or "", claim.get("condition") or ""
    m = _BASIS.search(text[:span[0]])
    if not m:
        return span
    one, unit = m["n"] in ("1", "한"), m["u"]
    fits = (one and (unit == "일" and role.startswith("daily") or unit in ("회", "번") and role.startswith("per_dose")
                     or basis == f"unit:{unit}") or basis.startswith("per:") and unit.lower() in ("g", "mg", "ml"))
    return [m.start(), span[1]] if fits else span


def _contained(tokens, spans, g):
    """"배를 담은", "배로 만든", "배가 들어 있어요": the ingredient is said to be in the product.

    The submitter names the ingredients, so this is a statement and not evidence. Merely naming one ("배의 단맛") says nothing more.
    """
    for a, b in spans:
        at = next((i for i, t in enumerate(tokens) if t.start >= b), len(tokens))
        if at >= len(tokens) or tokens[at].start != b:      # "고구마" inside "고구마말랭이" is the product's name
            continue
        while at < len(tokens) and tokens[at].tag in ("JKO", "JKS", "JX", "JKB", "MAG", "JC", "XR"):
            at += 1
        if at >= len(tokens) or tokens[at - 1].start < b:
            continue
        verb, after = tokens[at], tokens[at + 1:at + 3]
        held = verb.form == "들" and [t.form for t in after][1:] == ["있"]
        if (held or verb.tag.startswith("V") and verb.form in g._CONTAINS - g._CONSUME
                or verb.form in ("함유", "사용") and after and after[0].tag == "XSV"):
            while at + 1 < len(tokens) and tokens[at + 1].tag in ("XSV", "ETM", "EP", "EF"):
                at += 1
            yield a, tokens[at].start + tokens[at].len


def _cited_map(text, product):
    """Copy without the citation of its own record, and where each remaining character was."""
    kept = _without_record_number(text, product)
    if kept == text:
        return text, list(range(len(text) + 1))
    where, i = [], 0
    drop = [m.span() for m in re.finditer(_citation(product), text)]
    for i in range(len(text)):
        if not any(a <= i < b for a, b in drop):
            where.append(i)
    return kept, [*where, len(text)]


def _claim(surface, kind, span, evidence, detail=None):
    detail = detail or {}
    return {"text": surface, "kind": kind, "span": list(span) if span else None, "target": detail.get("target") or "",
            "value": detail.get("value") or "", "unit": detail.get("unit") or "", "basis": detail.get("basis") or "",
            "role": detail.get("condition") or "", "evidence": list(dict.fromkeys(evidence))}


def _records_behind(ids, verdict, ids_of):
    """The confirmed records a figure was matched against. A computed figure needs every record it was computed from."""
    facts = {f["id"]: f for f in verdict["facts"]}
    sentences = {e["source"]: e["text"] for e in verdict["evidence"]}
    out, queue = [], list(ids)
    for i in queue:
        fact = facts.get(i)
        if fact is None:
            return []
        if fact["derived_from"]:
            queue += [j for j in fact["derived_from"] if j not in queue]
            continue
        found = ids_of(sentences.get(fact["source"], ""))
        if not found:
            return []
        out += found
    return out


def _function_records(claims, text, product, facts, miss):
    """"…에 도움" is tied to the recognized function that covers it, not merely to the presence of some record."""
    from .function_scope import _FORM, _nouns, _targets, beyond_recognition
    if product["category"] != "HEALTH_FUNCTIONAL_FOOD":
        return []
    tokenize, out = claims.structure.g._analyzer().tokenize, []
    def states_function(fact):      # "도움을 주지 않음" recognizes nothing
        tokens = tokenize(fact["factText"])
        return any(not _denied(tokens, end) for _, _, end in _targets(tokens))
    recognized = [f for f in facts if any(_shown(f) == _shown(c) for c in product["confirmed"]) and states_function(f)]
    written = tokenize(text)
    told = {t.form for n in (product["title"], *product["ingredients"]) if n for t in tokenize(n)} | _FORM
    for _, start, end in _targets(written):
        said = [_nouns(tokenize(f["factText"])) | told for f in recognized]
        comma = max((t.start for t in written if t.tag == "SP" and start < t.start < end), default=None)
        if comma is not None and not any(_nouns(t for t in written if start <= t.start < comma) <= s for s in said):       # "한 잔, 혈행 개선에 도움"
            start = next(t.start for t in written if t.start > comma)
        # "임산부의 혈행 개선": whose or which function, when no record says so
        if not any(_nouns(t for t in written if start <= t.start < end) <= s for s in said):
            miss(text[start:end])
            continue
        behind = [] if _denied(written, end) else [fact_id(f) for f in recognized if not any(
            text[start:end] in other or other in text[start:end] for other in beyond_recognition(text, [f["factText"]], tokenize))]
        if behind:
            out.append(_claim(text[start:end], "기능성", [start, end], behind))
        else:
            miss(text[start:end])
    return out


UNSETTLED = "근거를 확인하지 못한 표현"


def _sense_words_only(adapter, text, product):
    """Is the engine's only objection a word it has no record for, and is each such word one that names a feeling or a sense?

    "소리", "고요" state nothing about the product. Any other unknown word may be what the product contains, so it stays.
    """
    from .clause_scope import SENSE
    claims = adapter.claims
    state = claims.state("a", text, product)
    v = state["v"]
    if set(v["output_codes"] or ()) != {"UNGROUNDED_TERM"} or v["input_security"] or v["extraction_failed"] or v["quantities"] \
            or v["foreign_ingredients"] or v["unconfirmed_ingredients"] or "UNSUPPORTED" in state["status"] or state["part"] \
            or claims.compare_claim(state) or claims.standard_conflict(state, product) or claims.ambiguous_size(state):
        return False
    words = claims.structure.g.ungrounded_terms(text, tuple(n for n in (product["title"], *product["ingredients"]) if n))
    return bool(words) and all(w in SENSE for w in words)


def _assess_local(job, text, facts, skipped):
    """(claims without evidence, record of every claim, what each clause of the copy is)."""
    from .clause_scope import clauses
    with _lock:
        found, records = _assess(job, text, facts, skipped)
        adapter = _load()
        product = adapter.product_of(job, facts, skipped)
        g = adapter.claims.structure.g
        names = [n for n in (product["title"], *product["ingredients"]) if n]
        spans = [m.span() for n in names for m in re.finditer(re.escape(n), text)]
        heads = {t.form for n in names for t in g._analyzer().tokenize(n)[-1:] if t.tag == "NNG" and len(t.form) > 1}
        if not names:       # 제품을 모르는 호출이면 문구를 맺는 이름말이 광고하는 물건이다
            heads = {t.form for t in g._analyzer().tokenize(text)[-1:] if t.tag == "NNG" and len(t.form) > 1}
        cited = [m.span() for m in re.finditer(_citation(product), text)] if _cited_map(text, product)[0] != text else []
        read = lambda records: clauses(
            text, records, g._analyzer().tokenize, lambda t: any(a <= t.start and t.start + t.len <= b for a, b in spans),
            lambda t: t.tag == "NNG" and (t.form in heads or t.form in ("제품", "간식", "음료", "차", "식품")),
            lambda form: not g.ungrounded_terms(form, ()), cited, {fact_id(f): f["factText"] for f in facts})
        if found == [UNSETTLED] and all(not r["evidence"] for r in records):
            # The engine met a word it has no record for, but named no claim. Every clause explained as no claim settles it.
            codes = set(adapter.claims.state("a", text, _proven(product)[0])["v"].get("output_codes") or ())
            if codes == {"UNGROUNDED_TERM"} and all(c["verdict"] == "NOT_A_CLAIM" for c in read([])):
                found, records = [], []
        return found, records, read(records)


def _assess(job, text, facts, skipped):
    """Verify the copy again with every statement made by the submitter withheld."""
    with _lock:
        adapter = _load()
        product = adapter.product_of(job, facts, skipped)
        original = text
        text, where = _cited_map(text, product)
        claims, names = adapter.claims, [n for n in (product["title"], *product["ingredients"]) if n]
        proven, known = _proven(product)
        squash = lambda value: re.sub(r"\s+", "", value)
        g = claims.structure.g
        tokenize = g._analyzer().tokenize
        usable = [f for f in facts if any(_shown(f) == _shown(c) for c in product["confirmed"])]
        ids_of = lambda part: _records_saying(_record_text(part), usable, tokenize) if part else []
        if len(squash(text)) > 8 and _confirmed_sentence(text, product["confirmed"]):
            same = [f for f in usable if _record_text(f["factText"]) == _record_text(text)]
            behind = [fact_id(f) for f in [f for f in same if _stated(f) == f["factText"]] or same]     # a record without extra terms first
            return [], [_claim(original, "문장", [0, len(original)], behind)]
        # "푸른솔정, 관절건강에 도움": the name that opens the copy is an address, not part of what is claimed
        if product["title"]:
            text = re.sub(rf"^\s*{re.escape(product['title'])}\s*[,:]", lambda m: " " * len(m.group()), text)
        found, spans, records, kinds = [], [], [], []

        def miss(surface, kind="근거 없음"):
            surface = " ".join(surface.split()).strip(" ,.!")
            if surface and kind != "근거 없음":
                kinds.append((surface, kind))
            if surface and not any(surface in other for other in found):
                found[:] = [other for other in found if other not in surface] + [surface]

        def unproven(surface):
            """A claim without evidence, with the kind of claim it is, at every place no record settles."""
            kind = next((k for part, k in kinds if part in surface or surface in part), "근거 없음")
            settled = [r["span"] for r in records if r["span"]]
            places = _places(text, surface) or [m.span() for m in re.finditer(re.escape(surface), text)]
            free = [p for p in places if not any(a <= p[0] and p[1] <= b for a, b in settled)]
            return [_claim(surface, kind, p, []) for p in free or [None]]

        def settle(surface, kind="근거 있음"):
            """Tie the words to the records that state them. A claim that was read is never dropped without a record."""
            places = _places(text, surface)
            evidence = [] if any(_denied(written, b) for _, b in places) else _records_saying(_record_text(surface), usable, tokenize, original, names)
            for place in places if evidence else ():
                if not any(r["span"] and r["span"][0] <= place[0] and place[1] <= r["span"][1] for r in records):
                    records.append(_claim(text[slice(*place)], kind, place, evidence))
            if not evidence:
                miss(surface, kind if kind != "근거 있음" else "근거 없음")

        # The duration of a person's own activity ("한 달 동안 시험을 치른") is not a product claim.
        blank = lambda m: " " * len(m.group())
        text = _ACTIVITY.sub(blank, text)
        with claims.memo():
            written = tokenize(text)
            state, ledger = claims.state("a", text, proven), claims.ledger("a", text, proven)
            passed = adapter.engine.decide("a", text, proven) == "통과"
            if not passed:      # "작은 행복" does not name "은행": names joined across a space from the middle of a word are set apart
                named, apart = [*state["v"]["foreign_ingredients"], *state["v"]["unconfirmed_ingredients"]], set()
                for name in {squash(n) for n in named}:
                    places = [m for m in re.finditer(r"\s*".join(map(re.escape, name)), text)]
                    if name in text or not places or not all(m.start() and re.match(r"[가-힣A-Za-z]", text[m.start() - 1]) for m in places):
                        apart = set()
                        break
                    apart |= {m.start() + k for m in places for k, c in enumerate(m.group()) if c.isspace()}
                if apart:
                    split = "".join("," if i in apart else c for i, c in enumerate(text))       # same length, so every position stays
                    state, ledger = claims.state("a", split, proven), claims.ledger("a", split, proven)
                    passed = adapter.engine.decide("a", split, proven) == "통과"
        for claim in ledger["claims"]:
            span, kind = claim.get("span"), claim["type"]
            if kind == "원료":        # ingredients missing from the product are collected below
                continue
            matched = claim["verdict"] in ("일치", "진술 일치")
            surface = text[span[0]:span[1]] if span else " ".join(v for v in (claim["target"], claim.get("condition")) if v)
            if kind == "원료 부위":
                # The food ingredient list says the part may be used, not that this product uses it.
                evidence = ids_of(claim["target"] + claim["condition"])
                if matched and (evidence or any(squash(claim["target"] + claim["condition"]) in squash(n) for n in names)):
                    if evidence:
                        records.append(_claim(surface, kind, span, evidence, claim))
                    continue
            elif kind == "수치" and matched and claim["source"] not in ("미검증", "접수 제품명"):
                # The record affirms the figure; "500mg이 아닙니다" says the opposite.
                evidence = [] if _denied(written, span[1]) else _records_behind(claim["evidence_ids"], state["v"], ids_of)
                if evidence:
                    span = _with_basis(text, span, claim)
                    surface = text[span[0]:span[1]]
                    spans.append(tuple(span))
                    records.append(_claim(surface, kind, span, evidence, claim))
                    continue
            miss(surface)
        verdict, sc = state["v"], claims.verifier.sc
        plain = "".join(" " if any(a <= i < b for a, b in spans) else c for i, c in enumerate(text))
        for name in sorted(names, key=len, reverse=True):
            plain = re.sub(re.escape(name), blank, plain)
        # Every remaining figure, in digits or Korean words, is one the evidence did not settle.
        plain = re.sub(r"365\s*일", blank, plain)
        tokens = claims.structure.g._analyzer().tokenize(plain)
        for number, unit in zip(tokens, tokens[1:]):
            if number.tag == "NR" and unit.tag == "NNB":
                miss(plain[number.start:unit.end])
        settled = [squash(sc.digitize(other)) for other in found]
        for m in re.finditer(r"\d[\d,.]*\s*[가-힣A-Za-zμ%]{0,4}", sc.digitize(plain)):
            if not any(squash(m.group())[:3] in other for other in settled) and (m.group() in text or not found):
                miss(m.group())
        for surface, kind in _unread(claims, text, names, known, product["category"] == "HEALTH_FUNCTIONAL_FOOD"):
            settle(surface, kind if kind != "근거 없음" else "근거 있음")
        for m in (*sc.ORIGIN_RE.finditer(text), *sc.FACT_RE.finditer(plain)):
            settle(m.group().strip())
        from .unread_claims import CONTENT
        held = [m.span() for n in product["ingredients"] if n for m in re.finditer(rf"(?<![가-힣A-Za-z]){re.escape(n)}", text)]
        for a, b in _contained(tokenize(text), held, g):
            settle(text[a:b], CONTENT)
        records += _function_records(claims, text, product, facts, miss)
        # Positions and words are those of the copy as it was submitted.
        def submitted(claim):
            if not claim["span"]:
                return claim
            a, b = claim["span"]
            span = [where[a], where[b - 1] + 1]
            return {**claim, "span": span, "text": original[slice(*span)]}
        result = lambda: (found, [submitted(r) for r in (*records, *(c for surface in found for c in unproven(surface)))])
        if passed:
            return result()
        for surface in _described(adapter, text, product, getattr(job, "text", "") or "")[1]:
            miss(surface)
        for name in (*verdict["foreign_ingredients"], *verdict["unconfirmed_ingredients"]):
            miss(name)
        if not found:
            miss(UNSETTLED)
        return result()


def _editable(text, product):
    """Exact quantity roles only. User statements can support drafts, never clearance."""
    if product["category"] != "GENERAL_FOOD" or product["skipped"]:
        return False
    feature = product["info"].get("PRODUCT_FEATURE", "")
    title = re.escape(product["title"])
    ingredients = [re.escape(i) for i in product["ingredients"] if i]
    if not ingredients or not title:
        return False
    raw = "(?:" + "|".join(ingredients) + ")"
    amount = r"([1-9]\d*)\s*ml"
    pack = re.fullmatch(r"1\s*(포|팩|병)\s*" + amount + r",\s*[1-9]\d*\s*\1(?:\s*구성)?", feature,re.I)
    bundle = re.fullmatch(amount + r"\s*병\s*[x×]\s*[1-9]\d*",feature,re.I)
    volume = re.fullmatch(rf"(?:{raw}(?:을|를)\s*담은\s*)?" + amount + rf"\s*{title}",text,re.I)
    if volume:
        return bool((bundle and bundle[1]==volume[1]) or (pack and pack[2]==volume[1]))
    if pack and not product["info"].get("INTAKE_METHOD"):
        serving = rf"한\s*{pack[1]}"
        unit = rf"{pack[2]}\s*ml"
        if re.fullmatch(rf"(?:매일|하루)\s*(?:아침|저녁)?\s*(?:{unit}\s*{serving}|{serving}\s*{unit})",text,re.I):
            return True
    # Dilution water is not product volume. Require an explicit single bag and no dose assertion.
    if (re.fullmatch(r"티백\s*1개\s*\d+g,\s*\d+개",feature)
            and not product["info"].get("INTAKE_METHOD")
            and re.fullmatch(r"물\s*[1-9]\d*(?:\.\d+)?\s*(?:ml|l)에\s*티백\s*1개를\s*우려\s*드세요",text,re.I)):
        return True
    return False


def _foreign_contents(adapter, text, product):
    """Does an amount carry something the product does not contain ("240ml 한 캔 산삼")?

    The verifier already checks what a pack "contains"; only the position was missed.
    """
    from .quantity_forms import as_contents
    form = as_contents(text)
    if form == text:
        return False
    codes = lambda value: set(adapter.claims.judge("c", value, product)["output_codes"])
    return bool((codes(form) - codes(text)) & {"NEW_INGREDIENT", "UNGROUNDED_TERM"})


def _without_record_number(text, product):
    """The recognition number of the very record the facts were read from is a citation, not a quantity."""
    if not product["confirmed"] or not product["recognitionNo"]:
        return text
    return re.sub(_citation(product), "", text)


def _citation(product):
    return rf"\s*\(?\s*(?<![\d-])제?\s*{re.escape(product['recognitionNo'])}\s*호?(?![\d-])\s*\)?"


def _base_rules(sc, text, product):
    """The existing rule check on another form of the copy."""
    names = [product["title"], *product["ingredients"]]
    return tuple(sc.check_suggestion(text, product_info=[*names, product["recognitionNo"], *product["info"].values()], names=names,
                                     confirmed_facts=product["confirmed"],
                                     health_functional=product["category"] == "HEALTH_FUNCTIONAL_FOOD"))


def _own_words(g, text, title, submitted):
    """Words the submitter's copy already uses for this product and that extend a noun of its name ("누룽지" -> "누룽지칩")."""
    nouns = [t.form for t in g._analyzer().tokenize(title) if t.tag in ("NNG", "NNP") and len(t.form) > 1]
    words = {"".join(form for form, _ in word) for word in g._words(text)}
    return [(w, n) for w in words if w in submitted for n in nouns if w.startswith(n) and w != n and w not in title.replace(" ", "")]


def _companions(g, text, functional):
    """"빵과 함께 즐기는": what the reader eats alongside. The verb decides; "빵과 함께 담은" is about the contents.

    A functional ingredient beside the product ("홍삼과 함께") still suggests its effect, so it stays under the check.
    """
    tokens, out = g._analyzer().tokenize(text), []
    for i, token in enumerate(tokens[:-2]):
        if token.form not in g._AND or token.tag not in ("JKB", "JC") or tokens[i + 1].form != "함께" or not i:
            continue
        verb = tokens[i + 2]
        start = i - 1
        while start and tokens[start - 1].tag in ("NNG", "NNP") and tokens[start - 1].start + tokens[start - 1].len == tokens[start].start:
            start -= 1
        named = "".join(t.form for t in tokens[start:i])
        if tokens[start].tag in ("NNG", "NNP") and not any(name in named for name in functional) and verb.tag.startswith("VV") and verb.form in g._CONSUME:
            out.append((tokens[start].start, verb.start))
    return out


def _described(adapter, text, product, submitted):
    """The copy with the product's own name for itself and the reader's side dish set aside, and what was set aside.

    Neither is confirmed, so the copy can only be a draft that names them. Everything else is checked again.
    """
    g, aside = adapter.claims.structure.g, []
    if product["category"] != "GENERAL_FOOD":
        return text, aside
    for start, end in reversed(_companions(g, text, adapter.claims.verifier._official_set())):
        aside.append(text[start:end].strip())
        text = text[:start] + text[end:]
    for word, noun in _own_words(g, text, product["title"], submitted):
        aside.append(word)
        text = text.replace(word, noun)
    return text, aside


def _same_composition(adapter, sc, text, product):
    """Another wording of the stated pack composition. The whole check runs again on the standard form."""
    from .quantity_forms import canonical, separate_name
    names = [product["title"], *product["ingredients"]]
    form = canonical(separate_name(text, product["title"], names), adapter.claims.structure.g._analyzer().tokenize, names)
    if form == text:
        return False
    return not adapter.combine(_base_rules(sc, form, product), form, product)


def _check_local(job, text, facts, base, skipped):
    from src.guardrail import suggestion_check as sc

    # The upstream research engine has process-global memoization and imports.
    with _lock:
        adapter = _load()

        product = adapter.product_of(job, facts, skipped)
        plain = _without_record_number(text, product)
        if plain != text:
            text, base = plain, _base_rules(sc, plain, product)
        parts = adapter.claims.parts.check(text, product, adapter.claims.INDEX)
        for part in parts:
            if part["status"] == "정보 부족" and part.get("conditions"):
                name = re.escape(part["plant"]) + r"\s*" + re.escape(part["part"])
                if re.search(name + r"\s*(?:을|를|이|가)?\s*(?:담|넣|함유|그대로)", text):
                    return ("UNVERIFIED",)
        # A declared cooking duration can resolve the number only. Origin still requires evidence.
        if (product["category"] == "GENERAL_FOOD" and not parts and set(base) <= {"NEW_NUMBER", "NEW_FACT"}
                and not product["info"].get("ORIGIN_MANUFACTURING")):
            claim = re.fullmatch(r"([1-9]\d*)시간\s*달인\s*(국산|국내산)\s*([가-힣]+?)의\s*(?:깊은|진한|풍부한)\s*(?:맛|향|풍미)", text)
            if claim and claim[3] in product["ingredients"]:
                feature = product["info"].get("PRODUCT_FEATURE", "")
                if re.fullmatch(rf"{claim[2]}\s*{claim[3]}(?:를|을)\s*{claim[1]}시간\s*달(?:였습니다|였어요|인 제품)\.?(?:\s*1병\s*\d+g)?", feature):
                    return ({"code": "NEW_FACT", "neededInfo": "ORIGIN_MANUFACTURING", "conflict": False},)
        if _foreign_contents(adapter, text, product):
            return tuple(base) or ("NEW_FACT",)
        if set(base) <= {"NEW_NUMBER"} and not parts and _editable(text, product):
            return ()
        target = text if base else _description(product, text)
        rules = adapter.combine(tuple(base), target, product)
        if rules and set(rules) <= {"NEW_NUMBER", "UNVERIFIED"} and not parts and _same_composition(adapter, sc, text, product):
            rules = ()
        if rules and set(rules) <= {"UNVERIFIED"} and not base and not parts:
            form, aside = _described(adapter, text, product, getattr(job, "text", "") or "")
            if aside and not _base_rules(sc, form, product) and not adapter.combine((), form, product):
                rules = ()
        rules = _against_records(adapter, text, product, rules)
        # The clause analysis has already settled these very words. The same signal does not hold the copy a second time.
        if tuple(rules) == ("UNVERIFIED",) and not base and not parts and _sense_words_only(adapter, text, product):
            found, _, read = _assess_local(job, text, facts, skipped)
            if not found and all(c["verdict"] == "NOT_A_CLAIM" for c in read):
                rules = ()
        return rules or adapter.needs_evidence(sc, text, product["confirmed"])
