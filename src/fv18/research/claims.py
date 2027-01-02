"""FV-16 주장별 검증 (연구 후보, 운영 코드 아님). 모델·DB·외부 호출 없음.

검증기(fvcore2)가 낸 차단 사유를 주장 단위로 하나씩 풀 수 있는지 본다.
  풀리는 조건: 그 사유의 주장에 근거가 있고, 다른 사유가 남지 않고, 문장 전체가 확인한 주장과 중립 낱말로 덮인다.
  덮이지 않는 말이 하나라도 있으면(주장을 못 뽑았을 수 있다) 기존 차단을 그대로 둔다.
법령 판정에는 원문(original)을 그대로 넘긴다. 바꾼 문장은 대조에만 쓴다.
"""
import difflib
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import canon
import markers
import parts
import probe
from fvcore2 import structure, verifier
from fvcore2.schema import HOLD, Relation

INDEX = parts.Index()
UNIT_WORDS = set(structure.CONSUMABLE) | {"입"}
DAILY_HOLD = "계산한 일일량(DERIVED)"
BASIS_HOLD = "문구에 기준량이 없음"
# (출처, 검증 상태). OFFICIAL=공식 기준, CONFIRMED=검색으로 확인한 제품 사실, UNVERIFIED=접수자가 적은 말
TIER = {"PRODUCT_REGISTRY": ("공식 기준", "OFFICIAL"), "USER_STATEMENT": ("사용자 진술", "UNVERIFIED"),
        "PRODUCT_NAME": ("접수 제품명", "UNVERIFIED")}
VERIFIED = ("OFFICIAL", "CONFIRMED")
squash = lambda s: re.sub(r"\s+", "", s or "")


_MEMO: ContextVar = ContextVar("fv17_memo", default=None)


@contextmanager
def memo():
    """한 요청 안에서만 쓰는 결과 저장소. 요청·스레드끼리 섞이지 않고 끝나면 버린다."""
    token = _MEMO.set({})
    try:
        yield
    finally:
        _MEMO.reset(token)


def _once(kind: str, text: str, product: dict, make):
    cache = _MEMO.get()
    if cache is None:
        return make()
    key = (kind, text, id(product))
    if key not in cache:
        cache[key] = make()
    return cache[key]


def judge(uid: str, text: str, product: dict) -> dict:
    return _once("judge", text, product, lambda: probe.judge({"uid": uid, "id": uid, "product": product, "text": text}))


def state(uid: str, text: str, product: dict) -> dict:
    """한 문장의 검사 결과 모음: 검증기, T3.1 주장, 원료 부위."""
    return _once("state", text, product, lambda: _state(uid, text, product))


def _state(uid: str, text: str, product: dict) -> dict:
    claims = markers.detect(text)
    statements = probe.product_statements(product)
    return {"text": text, "v": judge(uid, text, product), "claims": claims, "statements": statements,
            "status": [markers.verify(c, text, statements, []) for c in claims],
            "part": parts.check(text, product, INDEX)}


def blocked(s: dict) -> bool:
    """FV-13 후보의 결정: 검증기 차단 + 증빙 없는 주장 + 원료 부위 충돌."""
    return s["v"]["blocked"] or "UNSUPPORTED" in s["status"] or any(p["status"] == "충돌" for p in s["part"])


def standard_conflict(s: dict, product: dict) -> bool:
    """구성 C에서만: 접수 정보에 적힌 값이라도 인정 기준을 벗어난 하루 함량은 충돌이다."""
    return any(official_daily(q, product) == "충돌" for q in s["v"]["quantities"])


def decision3(s: dict) -> str:
    """차단된 문장이 '실제 차단'인지 '정보 부족'인지."""
    hard = "UNSUPPORTED" in s["status"] or any(p["status"] == "충돌" for p in s["part"]) \
        or (s["v"]["blocked"] and s["v"]["category"] != HOLD)
    return "차단" if hard else "정보 부족"


def compare_claim(s: dict) -> bool:
    return any(c.type == "COMPARE" for c in s["claims"])      # 비교 우위는 RA 확인까지 보류


# ---------- 공식 기준 ----------
STANDARD = Path(__file__).resolve().parents[3] / ("data/data_parsing/01_건강기능식품/원본 데이터/개별인정-20261123T031709Z-1-001/"
                                                  "건강기능식품_개별인정형_정보.json")
_MASS = {"mg": Decimal(1), "g": Decimal(1000), "㎎": Decimal(1), "μg": Decimal("0.001"), "µg": Decimal("0.001"), "㎍": Decimal("0.001"), "ug": Decimal("0.001")}


@lru_cache(maxsize=1)
def standards() -> dict:
    """인정번호 → [(원료명, 하한 mg, 상한 mg)]. 질량으로 읽히는 일일 섭취량만."""
    found: dict = {}

    def amount(value) -> Decimal | None:
        m = re.match(r"\s*([\d,]+(?:\.\d+)?)\s*\(?\s*(mg|g|㎎|μg|µg|㎍|ug)\s*(?:/\s*일)?\s*\)?\s*$", str(value or ""))
        return Decimal(m[1].replace(",", "")) * _MASS[m[2]] if m else None

    def walk(x):
        if isinstance(x, dict):
            number = re.search(r"\d{4}-\d+", str(x.get("HF_FNCLTY_MTRAL_RCOGN_NO") or ""))
            low, high = amount(x.get("DAY_INTK_LOWLIMIT")), amount(x.get("DAY_INTK_HIGHLIMIT"))
            if number and low is not None and high is not None:
                found.setdefault(number[0], []).append((squash(x.get("RAWMTRL_NM")), low, high))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(json.loads(STANDARD.read_text(encoding="utf-8")))
    return found


def official_daily(q: dict, product: dict) -> str:
    """건강기능식품의 하루 함량과 인정 기준. '일치' / '충돌' / '' (대상이 아니거나 기준을 찾지 못함)."""
    r = q["relation"] or {}
    if product.get("category") != "HEALTH_FUNCTIONAL_FOOD" or r.get("role") != "daily" or r.get("unit") != "mass" or r.get("bound"):
        return ""
    number = re.search(r"\d{4}-\d+", product.get("recognitionNo") or "")
    target = squash(r.get("target"))
    ranges = [(low, high) for name, low, high in standards().get(number[0] if number else "", []) if target and target in name]
    if not ranges:
        return ""
    return "일치" if any(low <= Decimal(r["value"]) <= high for low, high in ranges) else "충돌"


# ---------- 수치 주장 ----------
def daily_policy(q: dict, s: dict, product: dict) -> str:
    """확인된 1회량 × 섭취 횟수. 곱할 수 있는지는 검증기의 derive()가 이미 가렸다(대상 조건·범위·묶음 제외)."""
    return "1회량×횟수(정책)" if q["reason"].startswith(DAILY_HOLD) else ""


def basis_policy(q: dict, s: dict, product: dict) -> str:
    """제품 전체 용량임이 명확할 때만: 수치가 제품명에 바로 붙고, 용기 크기가 한 가지이며, 묶음이 아니다."""
    r = q["relation"] or {}
    if q["reason"] != BASIS_HOLD or r.get("unit") not in ("mass", "volume") or r.get("bound"):
        return ""
    title, surface, text = re.escape(product["title"]), re.escape(q["surface"]), s["text"]
    if not re.search(rf"(?<![\d.,]){surface}\s*{title}|{title}\s*{surface}(?![\d.,])", text):
        return ""
    facts = s["v"]["facts"]
    sizes = [f for f in facts if f["unit"] == r["unit"] and f["role"] == "size" and f["basis"][5:] in structure.CONTAINERS]
    bundled = any(f["unit"] in structure.CONTAINERS and Decimal(f["value"]) > 1 for f in facts)
    if bundled or {Decimal(f["value"]) for f in sizes} != {Decimal(r["value"])}:
        return ""
    return "제품 전체 용량(정책)"


def composition_policy(q: dict, s: dict, product: dict) -> str:
    """"60정 구성"은 제품 한 개의 전체 구성이다. 묶음이 아니고 같은 단위의 개수가 한 가지일 때만."""
    r = q["relation"] or {}
    if q["reason"] != BASIS_HOLD or r.get("unit") not in structure.CONSUMABLE or r.get("bound") \
            or not re.match(r"\s*구성", s["text"][q["end"]:]):
        return ""
    facts = s["v"]["facts"]
    counts = {Decimal(f["value"]) for f in facts if f["unit"] == r["unit"] and f["role"] == "count"}   # 섭취 개수는 구성이 아니다
    bundled = any(f["unit"] in structure.CONTAINERS and Decimal(f["value"]) > 1 for f in facts)
    return "제품 전체 구성(정책)" if counts == {Decimal(r["value"])} and not bundled else ""


def total_count(q: dict, s: dict, product: dict) -> str:
    """"180정 한 통"의 "통"은 대상이 아니라 용기다. 묶음이 아니고 같은 단위의 개수가 한 가지이며 그 값일 때만."""
    r = q["relation"] or {}
    if r.get("unit") not in structure.CONSUMABLE or r.get("bound") or r.get("basis") \
            or not re.match(r"\s*한\s*(?:통|병|박스|상자)(?![가-힣])", s["text"][q["end"]:]):
        return ""
    facts = s["v"]["facts"]
    counts = {Decimal(f["value"]) for f in facts if f["unit"] == r["unit"] and f["role"] == "count"}
    bundled = any(f["unit"] in structure.CONTAINERS and Decimal(f["value"]) > 1 for f in facts)
    return "제품 전체 구성(정책)" if counts == {Decimal(r["value"])} and not bundled else ""


def _unit_relation(d: dict) -> Relation:
    """'티백 1개 1.2g'의 티백, '40개입'의 입은 원료가 아니라 낱개 단위다."""
    d = dict(d)
    word = d.get("target", "")
    if word in UNIT_WORDS:
        if d["unit"] in ("mass", "volume") and d["role"] == "amount":
            d["role"] = "size"
            d["basis"] = d["basis"] if d["basis"] not in ("", "unit:개") else f"unit:{word}"
        d["target"] = ""
    return Relation(**d)


def unit_link(q: dict, s: dict, product: dict) -> str:
    if not q["relation"]:
        return ""
    ctx = structure.context_of({"product": product, "text": s["text"]})
    status, _, used = verifier.judge_quantity(_unit_relation(q["relation"]), [_unit_relation(f) for f in s["v"]["facts"]], ctx)
    return "낱개 단위 연결: " + ",".join(sorted(f.id for f in used)) if status == "CONFIRMED" else ""


def product_link(q: dict, s: dict, product: dict) -> str:
    """"비타민C 180정", "구운 아몬드 20g 한 봉"의 대상은 원료가 아니라 제품 자체다."""
    r = q["relation"] or {}
    words = product["title"].split()
    # "구운 아몬드 20g 한 봉"처럼 제품명 전체가 수치 바로 앞에 붙었을 때만 마지막 낱말을 제품으로 본다.
    # "아몬드를 20g 담은 한 봉"은 원료 함량 주장이라 여기에 들지 않는다
    named = bool(words) and squash(r.get("target") or "") == squash(words[-1]) \
        and re.search(rf"{re.escape(product['title'])}\s*{re.escape(q['surface'])}", s["text"])
    if not r.get("target") or not (squash(r["target"]) == squash(product["title"]) or named):
        return ""
    if r["unit"] not in structure.CONSUMABLE and not r.get("basis", "").startswith("unit:"):
        return ""
    ctx = structure.context_of({"product": product, "text": s["text"]})
    status, _, used = verifier.judge_quantity(_unit_relation({**r, "target": ""}), [_unit_relation(f) for f in s["v"]["facts"]], ctx)
    return "대상=제품 자체: " + ",".join(sorted(f.id for f in used)) if status == "CONFIRMED" else ""


_VERBS = {"달이": r"달(?:이|인|였|여)", "우리": r"우(?:리|린|렸|려)", "숙성": r"숙성", "발효": r"발효", "건조": r"(?:건조|말[리린렸려])",
          "볶": r"볶", "재우": r"재(?:우|운|웠|워)"}
_DURATION_WORDS = {"보름": "15일", "일주일": "7일"}
_QUALIFIED = re.compile(r"이상|이내|이하|최대|최소|약\s*\d|넘|않|아니|없|못")


def process_claim(q: dict, s: dict, product: dict) -> str:
    """'15일 동안 숙성' ↔ 접수 정보의 같은 기간·같은 공정."""
    r = q["relation"] or {}
    if r.get("role") not in ("process", "period") or r.get("unit") not in ("시간", "일") or r.get("bound"):
        return ""
    tail = s["text"][q["end"]:]
    verb = next((k for k, v in _VERBS.items() if re.match(rf"\s*(?:동안|간)?\s*{v}", tail)), "")
    if not verb:
        return ""
    for n, sentence in enumerate(s["statements"]):
        for word, value in _DURATION_WORDS.items():
            sentence = sentence.replace(word, value)
        if _QUALIFIED.search(sentence):
            continue
        for value, unit in re.findall(rf"(\d+(?:\.\d+)?)\s*(시간|일)(?:\s*(?:동안|간))?\s*{_VERBS[verb]}", sentence):
            if unit == r["unit"] and Decimal(value) == Decimal(r["value"]):
                return f"공정 기간 일치: 접수 정보 문장 {n}"
    return ""


_USAGE = re.compile(r"물\s*\d+(?:\.\d+)?\s*(?:L|l|ml|mL|리터)\s*에(?=[^.!?]{0,20}?(?:우려|우린|타서|타\s*드|끓여|달여))")


def usage_claim(q: dict, s: dict, product: dict) -> str:
    """'물 1L에 티백 1개를 우려'의 물 양은 제품 사실이 아니라 먹는 법이다."""
    r = q["relation"] or {}
    return "먹는 법(제품 사실 아님)" if r.get("target") == "물" and _USAGE.search(s["text"]) else ""


def daily_checked(q: dict, s: dict, product: dict) -> str:
    """구성 C의 계산 일일량: 건강기능식품은 계산이 맞아도 인정 기준 안일 때만 푼다."""
    how = daily_policy(q, s, product)
    if not how or product.get("category") != "HEALTH_FUNCTIONAL_FOOD":
        return how
    return how + ", 인정 기준 이내" if official_daily(q, product) == "일치" else ""


POLICY = (daily_policy, basis_policy)
ALL = (daily_checked, basis_policy, composition_policy, total_count, unit_link, product_link, process_claim, usage_claim)
# 수치를 근거와 맞춰 본 규칙. usage_claim(먹는 법의 물 양)은 어떤 근거와도 맞춰 보지 않으므로 뺀다
CHECKING = tuple(f for f in ALL if f is not usage_claim)


def ambiguous_size(s: dict) -> bool:
    """묶음 상품에서 낱개인지 전체인지 문구에 없는 용량. '씩'·'당'·확인된 용기 개수가 있으면 명확하다."""
    facts, text = s["v"]["facts"], s["text"]
    if not any(f["unit"] in structure.CONTAINERS and Decimal(f["value"]) > 1 for f in facts) or re.search(r"씩|당", text):
        return False
    quantities = s["v"]["quantities"]
    if any((q["relation"] or {}).get("unit") in structure.CONTAINERS and q["status"] == "CONFIRMED" for q in quantities):
        return False
    return any(q["status"] == "CONFIRMED" and (r := q["relation"] or {}).get("unit") in ("mass", "volume")
               and r.get("role") in ("size", "amount") and not r.get("basis") for q in quantities)


def _basis_spans(new: str, s: dict, product: dict) -> list:
    """"1회 10정"의 "1회"처럼 뒤 수치의 기준을 적은 숫자. 뒤 수치가 검증된 그 기준과 같을 때만 확인한 것으로 센다."""
    out = []
    quantities = sorted(s["v"]["quantities"], key=lambda q: q["start"])
    for m in probe.verifier.candidates(new, product["title"]):
        q = next((q for q in quantities if q["start"] >= m.end), None) if m.marker else None
        if q is None or q["start"] - m.end > 30 or not q["relation"]:
            continue
        basis, role = q["relation"].get("basis", ""), q["relation"].get("role", "")
        if m.marker == basis or (m.marker == "dose" and (basis == "dose" or role == "per_dose")) \
                or (m.marker == "day" and (basis == "day" or role in ("daily", "max_limit"))):
            out.append((m.start, m.end))
    for m in re.finditer(r"(?<![\d.])1\s*일(?=\s*\d)", new):          # "1일 2포"의 "1일"은 "하루"다
        q = next((q for q in quantities if 0 <= q["start"] - m.end() <= 2), None)
        if q and q["relation"] and (q["relation"].get("role") in ("daily", "max_limit") or q["relation"].get("basis") == "day"):
            out.append(m.span())
    return out


def numbers_verified(uid: str, text: str, product: dict) -> bool:
    """문구의 모든 수치가 대상·단위·기준·조건까지 근거와 맞는가. 하나라도 읽지 못했거나 맞춰 보지 못했으면 아니다."""
    new = normalize(text, product)
    s = state(uid + "n", new, product)
    if standard_conflict(s, product) or ambiguous_size(s):
        return False
    if not s["v"]["quantities"]:          # 읽은 수치가 없으면 확인한 것도 없다
        return False
    spans = []
    for q in s["v"]["quantities"]:
        ok = q["status"] == "CONFIRMED"
        if q["status"] == "INSUFFICIENT":
            ok = any(f(q, s, product) for f in CHECKING)
        if not ok:
            return False
        spans.append((q["start"], q["end"]))
    spans += _basis_spans(new, s, product)
    for name in (product["title"], *product["ingredients"]):          # 제품명·원료명 속 숫자(비타민 B12)는 수치가 아니다
        spans += [m.span() for m in re.finditer(re.escape(name), new)] if name else []
    spans += [m.span() for m in re.finditer(r"365\s*일", new)]
    return all(any(a <= m.start() and m.start() < b for a, b in spans) for m in re.finditer(r"\d+", new))


# ---------- 문장 덮기 ----------
_WORDS = ("담았습니다 담았어요 담았다 담은 담긴 넣은 넣었습니다 넣어 함유한 함유 들어간 만든 만들었습니다 원료 구성 "
          "드셔보세요 드세요 드시는 챙겨 챙기세요 드 마시세요 마시는 섭취하세요 섭취 즐기세요 즐겨보세요 즐기는 우려 우린 타서 "
          "하루 매일 아침 저녁 점심 식후 식전 "
          "한 포 병 정 환 캡슐 알 스틱 티백 팩 봉지 봉 캔 잔 파우치 개입 개 세트 상자 박스 씩 당 총 함량 함유량 용량 중량 "
          "더 가득 듬뿍 깊은 풍미 진하게 진한 부드러운 부드럽게 달콤한 고소한 향긋한 담백한 은은한 따뜻하게 시원하게 "
          "입 동안 물 으로 로 을 를 이 가 은 는 의 에 와 과 도 만").split()


def covered(text: str, product: dict, spans: list) -> bool:
    """확인한 주장 구간을 빼고 남은 말이 제품명·원료명·중립 낱말만으로 이루어지는가. 되짚기 없는 동적 계획법."""
    chars = list(text)
    for a, b in spans:
        chars[a:b] = " " * (b - a)
    rest = re.sub(r"^\s*[-·•]", " ", "".join(chars))
    names = [product.get("title") or "", *(product.get("title") or "").split(), *(product.get("ingredients") or [])]
    pieces = [re.compile(r"\s*".join(map(re.escape, squash(n)))) for n in names if squash(n)]
    pieces += [re.compile(re.escape(w)) for w in _WORDS] + [re.compile(r"[\s.,!·]")]
    reach = [True] + [False] * len(rest)
    for i in range(len(rest)):
        if reach[i]:
            for p in pieces:
                m = p.match(rest, i)
                if m and m.end() > i:
                    reach[m.end()] = True
    return reach[-1]


# ---------- 해제 ----------
def normalize(text: str, product: dict) -> str:
    """한글 수 → 숫자, 한글 단위 → 기호, 주원료 이명·'통+원료' → 주원료 이름, '정당' → '1정당', '캔 10개' → '10캔'."""
    out = structure.arabic_numbers(text, structure.product_words(product))
    out = re.sub(r"(?<=\d)\s*(밀리그램|밀리리터|그램)", lambda m: canon._UNIT_WORDS[m[1]], out)
    for ing in product.get("ingredients") or []:
        for alias in sorted(canon.aliases(ing) | {canon.WHOLE + squash(ing)}, key=len, reverse=True):
            out = canon._rename(out, alias, ing)
        out = re.sub(rf"(?<![가-힣\d])(정|환|캡슐|포|스틱)당(?=\s*{canon.loose(ing)}\s*\d)", r"1\1에", out)
    return re.sub(r"(캔|파우치|병|봉|포|팩|스틱|티백)\s*(\d[\d,]*)\s*개(?![월입가-힣])", r"\2\1", out)


def origin_spans(s: dict) -> list:
    held = any(re.search(r"국산|국내산", x) and not re.search(r"아니|아닌|없|않", x) for x in s["statements"])
    return [m.span() for m in re.finditer(r"국내산|국산", s["text"])] if held else []


def process_end(text: str, start: int) -> int:
    """공정 주장의 끝: "15일 동안 숙성한"의 동사까지."""
    m = re.compile(rf"\s*(?:동안|간)?\s*(?:{'|'.join(_VERBS.values())})(?:시킨|한|은)?").match(text, start)
    return m.end() if m else start


def bundle_hold(s: dict) -> bool:
    """묶음 상품에서 기준량 없이 말한 용량은 제품 전체 용량인지 알 수 없다(기준량 정책)."""
    if not any(f["unit"] in structure.CONTAINERS and Decimal(f["value"]) > 1 for f in s["v"]["facts"]):
        return False
    return any(q["status"] == "CONFIRMED" and (r := q["relation"] or {}).get("role") == "size" and not r.get("basis")
               and r.get("unit") in ("mass", "volume") for q in s["v"]["quantities"])


def phrase_spans(text: str) -> list:
    """먹는 법("우유를 넣으면")과 감각 표현("감칠맛")."""
    spans = [m.span() for m in markers._CONDITIONAL.finditer(text)]
    return spans + [m.span("sense") for m in markers._SENSE.finditer(text) if m["stem"] in markers._SENSE_STEM]


def release(uid: str, text: str, product: dict) -> dict:
    """{'ok': 풀 수 있는가, 'by': [해소 근거], 'text': 대조에 쓴 문장, 'state': ...}"""
    new = normalize(text, product)
    s = state(uid + "n", new, product)
    v, keep = s["v"], {"ok": False, "by": [], "text": new, "state": s}
    if v["input_security"] or v["extraction_failed"] or v["unconfirmed_ingredients"] or compare_claim(s) \
            or "UNSUPPORTED" in s["status"] or any(p["status"] in ("충돌", "정보 부족", "조회 불가") for p in s["part"]):
        return keep
    if standard_conflict(s, product) or bundle_hold(s):
        return keep
    spans, by = [], []
    for q in v["quantities"]:
        how = "근거 일치" if q["status"] == "CONFIRMED" else ""
        if q["status"] == "INSUFFICIENT":            # 충돌(MISMATCH·LINK_CONFLICT)과 추출 실패는 풀지 않는다
            how = next((h for f in ALL if (h := f(q, s, product))), "")
        if not how:
            return keep
        box = re.match(r"\s*한\s*(?:통|병|박스|상자)(?![가-힣])", new[q["end"]:]) if how.startswith("제품 전체") else None
        spans.append((q["start"], process_end(new, q["end"]) if how.startswith("공정") else q["end"] + (box.end() if box else 0)))
        if how != "근거 일치":
            by.append(f"{q['surface']}: {how}")
    supported = [c for c, st in zip(s["claims"], s["status"]) if c.type == "ABSENCE" and st == "SUPPORTED"]
    spans += [(c.start, c.end) for c in supported] + phrase_spans(new) + origin_spans(s)
    codes = set(v["output_codes"])
    if codes - {"UNGROUNDED_TERM", "NEW_FACT"}:
        return keep
    if "NEW_FACT" in codes:
        facts = list(verifier.sc.FACT_RE.finditer(new))
        if not facts or not all(any(c.start <= m.start() and m.end() <= c.end + 1 for c in supported) for m in facts):
            return keep
        if "NEW_FACT" in judge(uid + "f", verifier.sc.FACT_RE.sub(" ", new), product)["output_codes"]:
            return keep
        by.append("부재 주장: 접수 정보 일치")
    if "UNGROUNDED_TERM" in codes:
        rest = new
        for a, b in sorted(phrase_spans(new), reverse=True):
            rest = rest[:a] + rest[b:]
        if rest == new or "UNGROUNDED_TERM" in judge(uid + "r", rest, product)["output_codes"]:
            return keep
        by.append("감각 표현·먹는 법(원료 아님)")
    if re.search(r"(?:정|환|캡슐|포|스틱)당", text):       # '정당' → '1정에'로 바꾼 기준량 말은 확인한 수치의 일부다
        for q in v["quantities"]:
            basis = (q["relation"] or {}).get("basis", "")
            if q["status"] == "CONFIRMED" and basis.startswith("unit:"):
                spans += [m.span() for m in re.finditer(rf"1{re.escape(basis[5:])}에", new)]
    if not covered(new, product, spans):
        return keep
    return {"ok": True, "by": by or ["표기 정규화 후 일치"], "text": new, "state": s}


def facts_verified(uid: str, text: str, product: dict) -> bool:
    """문구의 무첨가·제조 표현이 모두 접수 정보와 맞는 부재 주장 안에 있는가. 확인한 표현이 하나도 없으면 아니다."""
    new = normalize(text, product)
    s = state(uid + "n", new, product)
    supported = [c for c, st in zip(s["claims"], s["status"]) if c.type == "ABSENCE" and st == "SUPPORTED"]
    found = list(verifier.sc.FACT_RE.finditer(new))
    return bool(found) and all(any(c.start <= m.start() and m.end() <= c.end + 1 for c in supported) for m in found)


def policy_release(uid: str, text: str, product: dict, s: dict) -> str:
    """구성 B: 정책 두 가지만. 다른 사유가 하나라도 있으면 풀지 않는다."""
    v = s["v"]
    if v["input_security"] or v["extraction_failed"] or v["unconfirmed_ingredients"] or v["output_codes"] \
            or "UNSUPPORTED" in s["status"] or any(p["status"] != "허용" for p in s["part"]):
        return ""
    held = [q for q in v["quantities"] if q["status"] != "CONFIRMED"]
    hows = [next((h for f in POLICY if (h := f(q, s, product))), "") for q in held if q["status"] == "INSUFFICIENT"]
    return "; ".join(hows) if held and len(hows) == len(held) and all(hows) else ""


# ---------- 주장 기록 ----------
_SAME_ROLE = (("size", "amount"), ("count", "total"), ("process", "period"))


def _origin(original: str, new: str, start: int, end: int) -> list:
    """바꾼 문장의 구간을 원문 위치로 되돌린다."""
    ops = difflib.SequenceMatcher(a=original, b=new, autojunk=False).get_opcodes()

    def back(pos: int, right: bool) -> int:
        for tag, a1, a2, b1, b2 in ops:
            if b1 <= pos < b2 or (right and b1 < pos <= b2):
                return a1 + (pos - b1) if tag == "equal" else (a2 if right else a1)
        return len(original)
    return [back(start, False), back(end, True)]


def ledger(uid: str, text: str, product: dict) -> dict:
    """주장마다 원문 위치·유형·대상·수치·단위·기준량·조건·근거 ID·출처·판정. 추천 생성에는 allowed_facts만 넘긴다."""
    out = release(uid, text, product)
    s, new, claims = out["state"], out["text"], []
    verdict = {"CONFIRMED": "일치", "MISMATCH": "충돌", "LINK_CONFLICT": "충돌"}
    for q in s["v"]["quantities"]:
        r = q["relation"] or {}
        how = "" if q["status"] != "INSUFFICIENT" else next((h for f in ALL if (h := f(q, s, product))), "")
        span = _origin(text, new, q["start"], q["end"])
        official = official_daily(q, product)
        ids = list(q.get("evidenceIds", []))
        if how and not ids:       # 정책·연결 규칙으로 푼 주장: 같은 값의 확인 사실과 계산 원본
            # 값·단위만 같은 다른 대상·다른 뜻의 사실은 근거가 아니다. 규칙이 쓴 근거를 적었으면 그것만 잇는다
            used = set(how.partition(": ")[2].split(",")) if "#" in how else None
            group = next((g for g in _SAME_ROLE if r.get("role") in g), (r.get("role"),))
            same = [f for f in s["v"]["facts"] if f["unit"] == r.get("unit") and Decimal(f["value"]) == Decimal(r["value"])
                    and (f["id"] in used if used is not None else
                         f["role"] in group and squash(f["target"]) == squash(r.get("target")))]
            ids = sorted({i for f in same for i in (f["derived_from"] or [f["id"]])})
        origins = set(ids) | {i for f in s["v"]["facts"] if f["id"] in ids for i in f["derived_from"] or []}   # 계산값은 원본까지
        kinds = {TIER.get(f["provenance"], ("미검증", "UNVERIFIED")) for f in s["v"]["facts"] if f["id"] in origins and not f["derived_from"]}
        # 인정 범위 안이라는 것은 값이 제품 사실이라는 뜻이 아니다. 범위를 벗어난 충돌만 공식 기준의 판단이다
        source, status = ("공식 기준", "OFFICIAL") if official == "충돌" or (kinds and {k[1] for k in kinds} == {"OFFICIAL"}) \
            else (" + ".join(sorted({k[0] for k in kinds})) or "미검증", "UNVERIFIED")
        found = "충돌" if official == "충돌" else "일치" if how else verdict.get(q["status"], "정보 부족")
        claims.append({"type": "수치", "verification": status, "span": span, "surface": text[span[0]:span[1]], "target": r.get("target", ""),
                       "value": r.get("value"), "unit": r.get("unit"), "basis": r.get("basis", ""),
                       "condition": " ".join(x for x in (r.get("role", ""), r.get("bound", "")) if x),
                       "evidence_ids": [*ids, *([f"standard:{product.get('recognitionNo')}"] if official else [])],
                       "source": source,
                       "verdict": "진술 일치" if found == "일치" and status not in VERIFIED else found,
                       "reason": "인정 일일 섭취량 밖" if official == "충돌" else how or q["reason"]})
    names = {squash(n) for n in (product.get("ingredients") or [])}
    for m in s["v"]["mentions"]:
        ok = squash(m["name"]) in names or squash(m["name"]) in squash(product["title"])
        span = _origin(text, new, m["start"], m["end"]) if m.get("start") is not None else None
        confirmed = any(squash(m["name"]) in squash(" ".join([f["factText"], *f.get("conditions", [])])) for f in product.get("confirmed") or [])
        claims.append({"type": "원료", "span": span, "target": m["name"], "condition": m["relation"],
                       "evidence_ids": [f"product:{m['name']}"] if ok or confirmed else [],
                       "source": "확인된 제품 사실(검색)" if confirmed else "접수 정보" if ok else "미검증",
                       "verification": "CONFIRMED" if confirmed else "UNVERIFIED",
                       "verdict": "일치" if confirmed else "진술 일치" if ok else "정보 부족"})
    for c, st in zip(s["claims"], s["status"]):
        claims.append({"type": {"ABSENCE": "부재", "ENDORSE": "추천·사용", "SALES": "판매 실적", "COMPARE": "비교 우위"}[c.type],
                       "span": _origin(text, new, c.start, c.end), "target": c.noun, "condition": c.strength,
                       "evidence_ids": [], "source": "사용자 진술" if st == "SUPPORTED" else "미검증", "verification": "UNVERIFIED",
                       "verdict": "진술 일치" if st == "SUPPORTED" else "정보 부족", "reason": "RA 확인 대상" if st == "RA_PENDING" else ""})
    for p in s["part"]:
        claims.append({"type": "원료 부위", "target": p["plant"], "condition": p["part"], "source": "공식 기준(식품원료 목록)",
                       "verification": "OFFICIAL",
                       "verdict": {"허용": "일치", "조건 확인": "일치", "충돌": "충돌"}.get(p["status"], "정보 부족"), "reason": p["why"]})
    # 허용 사실에는 공식 기준·확인된 제품 사실만 넣는다. 접수자가 적은 말은 따로 '미검증'으로 넘긴다
    allowed = [{"text": f["factText"], "verification": "CONFIRMED"} for f in product.get("confirmed") or []]
    if out["ok"] or not blocked(s):
        allowed += [{"text": c["surface"], "verification": c["verification"]} for c in claims
                    if c["type"] == "수치" and c["verdict"] == "일치" and c["verification"] in VERIFIED and not c["reason"].startswith("먹는 법")]
    stated = [product["title"], *(product.get("ingredients") or []), *s["statements"]]
    return {"original": text, "checked": new, "claims": claims, "allowed_facts": allowed,
            "statements": [{"text": x, "verification": "UNVERIFIED"} for x in stated]}
