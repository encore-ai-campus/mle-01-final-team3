"""FV-10.2 문장 구조 규칙. 수치 후보의 값·단위·위치는 바꾸지 않고, 그 수치가 문장에서 무엇에 붙는지만 정한다.

adjust()        후보의 대상(head)·문맥 역할·기준량 (문구와 제품 정보에 똑같이 적용)
held_foreign()  제품에 없는 원료가 담김·어우러짐의 서술어에 붙어 있는가 (식품원료 사전)
"""
from __future__ import annotations

import json
import re
from collections import deque
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

from . import TMP
from fvsrc.guardrail import grounding as g



@dataclass(frozen=True)
class Context:
    """요청 하나에서만 쓰는 값. 만든 뒤에는 바꾸지 않고 인자로 넘긴다."""

    listed: frozenset      # 제품 주원료(공백 없음)
    plain: bool            # 문구가 수치·제품명·주원료·포장 말로만 이루어졌는가
    each: frozenset        # 횟수 없이 "씩"을 쓴 값


def context_of(case: dict) -> Context:
    product = case["product"]
    return Context(listed=frozenset(n.replace(" ", "") for n in product["ingredients"]),
                   plain=plain_claim(case["text"], product["title"], product["ingredients"]),
                   each=each_values(case["text"]))


DICTIONARY = TMP.parent / "data/data_parsing/02_일반식품/원본 데이터/식품원료/food_raw_material.jsonl"
CONTAINERS = ("병", "박스", "상자", "통", "봉", "봉지", "팩", "세트", "갑")
CONSUMABLE = ("정", "포", "환", "캡슐", "알", "스틱", "티백", "병", "봉", "팩", "캔", "잔", "파우치", "개")
_NOT_SUBSTANCE = {*CONSUMABLE, *CONTAINERS, "총", "하루", "매일", "아침", "저녁", "점심", "식전", "식후", "회", "일", "번", "분", "최대",
                  "용량", "중량", "규격", "당", "구성", "기준", "섭취량", "권장량", "함량", "함유량", "씩"}
_PERIODS = ("일", "시간", "분", "개월", "년")
# "정성을 담은 80ml"의 앞말. 이 목록·제품명·포장 단위가 아닌 앞말은 성분 후보로 남긴다(사전에 없는 원료가 새지 않게)
_ABSTRACT = {"정성", "마음", "사랑", "자연", "계절", "건강", "활력", "맛", "향", "가치", "진심"}
_DAY = re.compile(r"(?:하루|매일|(?<![\d.])1\s*일(?![가-힣]))")
_TIMES = re.compile(r"(?:\d|한|두|세|네)\s*(?:회|번)")
_PACK_AFTER = re.compile(r"\s*(?:로|으로|짜리|구성|들이|입(?![가-힣])|세트|분량|박스)")
_CLAUSE = re.compile(r"(?<!\d)[,.]|[,.](?!\d)|[!?\n]")
_REVERSE = re.compile(r"\s*에\s*(?:담|넣|함유|들)")
_TOTAL_WORD = re.compile(r"(?:총|전부|모두|다\s*합|합쳐|합치|합해|합산|통틀)")
_FILLED_WITH = (re.compile(r"\s*(?:을|를)\s*([가-힣]{2,}?)(?:으로|로)\s*(?:채|가득)"),     # "500g을 도라지로 채운"
                re.compile(r"\s*(?:의\s*)?([가-힣]{2,}?)(?:을|를|만)\s*(?:담|넣|채)"))       # "500g 도라지를 담은"
# 제품에 담겼다고 말하는 서술어. 원료 이름 뒤에 조사·"향"·"함께"를 두고 붙은 것만 본다
_HOLDS = (r"(?:\s*향)?\s*(?:을|를|이|가|와|과|도|의|까지)?\s*(?:함께\s*|듬뿍\s*|더\s*)?"
          r"(?:담|넣|들어|든(?![가-힣])|더하|더한|더해|스민|스며|스미|어우러|배어|밴|곁들|섞|함유)")


def before_number(text: str, start: int) -> tuple[str, bool]:
    """(수치에 붙은 성분 명사, 앞 구조로 보아 크기 표현인가).

    "산삼 한 캔 240ml"처럼 "한 캔"은 건너뛰고 그 앞 명사를 본다. 관형절("담은")·절 시작 뒤의 수치는 크기다.
    """
    # 바로 앞의 명사만 보므로 글 처음부터 다시 분석하지 않고 직전 문장부터 본다 (검사하는 문구를 자르는 것은 아니다)
    ends = [m.end() for m in re.finditer(r"[.!?\n]\s+", text[:start])]
    head = text[ends[-2] if len(ends) > 1 else 0:start]
    if len(head) > 200:          # 마침표 없는 긴 글은 바로 앞만 분석한다 (보는 것은 수치 앞의 명사뿐이다)
        head = head[head.find(" ", len(head) - 200) + 1 if " " in head[-200:] else len(head) - 200:]
    tokens = [t for t in g._analyzer().tokenize(head) if t.tag not in ("SS", "SSO", "SSC", "SW")]

    def skip_josa():
        while tokens and (tokens[-1].tag.startswith("J") or tokens[-1].form in ("함량", "함유량", "당")):
            tokens.pop()

    skip_josa()
    if len(tokens) >= 2 and tokens[-1].form in (*CONSUMABLE, *CONTAINERS) and tokens[-2].form in ("한", "1"):
        del tokens[-2:]
        skip_josa()
    if not tokens or tokens[-1].tag in ("SP", "SF", "ETM"):
        return "", True
    run = []
    while tokens and tokens[-1].tag in ("NNG", "NNP", "SL", "SH", "NNB", "XSN", "XPN") and tokens[-1].form not in _NOT_SUBSTANCE:
        run.insert(0, tokens.pop())
    word = "".join(t.form for t in run)
    if not word:
        return "", False
    return word, False



_QUANTITY = r"\d[\d,]*(?:\.\d+)?\s*(?:mg|kg|g|ml|mL|l|L|리터|밀리리터|그램|정|포|병|캔|봉|환|캡슐|스틱|팩|파우치|개입|개|알)?"
_PACK_WORDS = (r"(?:한|1)\s*(?:봉지|병|포|봉|캔|팩|스틱|파우치|통|박스|상자|환|정|캡슐|갑)(?:에)?",
               r"구성(?:했어요|했습니다|입니다|이에요)?", r"으로|로", "의", "총", "용량", "규격", "들이", "짜리", "입", "씩", "세트", "제품")


def plain_claim(text: str, title: str, ingredients: list) -> bool:
    """기준량 없는 수치를 새로 확인해 줄 수 있는 문구. 모르는 말이 하나라도 남으면 아니다(증정·비교·과장이 새지 않게)."""
    rest = text
    for name in ingredients:      # "벌꿀을 담은", "여주로 만든", "여주를 원료로 담은": 주원료를 담았다는 말
        rest = re.sub(re.escape(name) + r"(?:을|를|이|가|로|으로)?\s*(?:원료로\s*)?(?:담은|담아\s*만든|만든|들어간|넣은)", " ", rest)
    rest = re.sub(rf"(?:{'|'.join(sorted(_ABSTRACT))})(?:을|를)\s*담은|씩\s*담은", " ", rest)
    rest = re.sub(_QUANTITY, " ", rest)
    for word in sorted([*title.split(), *ingredients], key=len, reverse=True):
        rest = rest.replace(word, " ")
    for pattern in _PACK_WORDS:
        rest = re.sub(pattern, " ", rest)
    return not re.sub(r"[\s.,!·]", "", rest)


def each_values(text: str) -> frozenset:
    """"하루에 9정씩"처럼 횟수 없이 "씩"을 쓴 값. 1회량으로도 읽힌다."""
    if not _DAY.search(text) or _TIMES.search(text):
        return frozenset()
    return frozenset(Decimal(v.replace(",", "")) for v in re.findall(r"(\d[\d,]*)\s*(?:정|포|환|캡슐|스틱|팩|알|병|봉|개)\s*씩", text))


# 최대량·범위·대상 조건이 적힌 문장의 값은 곱해서 새 값을 만들지 않는다
_NO_COMBINE = re.compile(r"이내|이하|이상|까지|최대|최소|초과|넘기|넘지|또는|[~∼]|\d\s*-\s*\d|성인|어린이|유아|소아|청소년|임산부|수유부|고령|\d\s*세(?!트)|씩\s*(?:늘|줄)")


def combinable(sentence: str) -> bool:
    return not _NO_COMBINE.search(sentence)


# 한글로 적은 수. 바른 꼴이면 숫자로 바꿔 검증하고, 바꾸지 못하면("이삼 정") 보류한다.
# "하루 일정 챙기기"처럼 수가 아닌 말이 많아, 개수는 "씩"이나 먹는다는 말이 뒤따를 때만 본다
_HANGUL = "[일이삼사오육칠팔구십백천]"
_GROUPS = rf"{_HANGUL}+(?:\s+{_HANGUL}+){{0,4}}"          # "이천 오백"은 통째로 읽는다
# 앞에 이런 말이 있으면 수의 일부만 읽은 것이다("2천", "일만 오천", "오 점 오", "삼분의 일") → 바꾸지 않는다
_PARTIAL = re.compile(r"(?:[\d,.만억조점]|분의)\s*$")
_INTAKE = r"(?=씩|\s*(?:드세|드시|드실|먹|섭취|챙[기겨]))"
_UNREAD = (re.compile(rf"(?:하루|매일|1\s*일)\s*(?:에)?\s*(?!일\s*정\s*챙)(?P<n>{_GROUPS})\s*(?:정|포|환|캡슐|알){_INTAKE}"),
           re.compile(rf"(?<![가-힣])(?P<n>{_GROUPS})\s*(?:mg|g|ml|mL|밀리그램|그램|밀리리터|퍼센트|%|프로(?![가-힣]))"))
_DIGIT = {c: i for i, c in enumerate("일이삼사오육칠팔구", 1)}
_WELL_FORMED = re.compile("".join(f"(?:[이삼사오육칠팔구]?{unit})?" for unit in "천백십") + "[일이삼사오육칠팔구]?")


def _number(word: str) -> int | None:
    if not _WELL_FORMED.fullmatch(word):
        return None
    total = digit = 0
    for c in word:
        if c in _DIGIT:
            digit = _DIGIT[c]
        else:
            total, digit = total + (digit or 1) * {"십": 10, "백": 100, "천": 1000}[c], 0
    return total + digit


def product_words(product: dict) -> str:
    return re.sub(r"\s+", "", " ".join([product["title"], *product["ingredients"]]))


def _is_product_word(m, names: str) -> bool:
    """"육포"처럼 수처럼 보이지만 제품명·주원료에 있는 말."""
    return "".join(m.string[m.start("n"):m.end()].split()) in names


def arabic_numbers(text: str, names: str = "") -> str:
    for pattern in _UNREAD:
        def convert(m):
            value = _number("".join(m["n"].split()))
            if value is None or _PARTIAL.search(m.string[:m.start("n")]) or _is_product_word(m, names):
                return m[0]
            return m[0][:m.start("n") - m.start()] + str(value) + m[0][m.end("n") - m.start():]
        text = pattern.sub(convert, text)
    return text


def unread_numbers(text: str, spans: list, names: str = "") -> list:
    """(표면, 시작, 끝). 숫자로 바꾸지 못한 한글 수. 이미 후보로 읽은 곳은 뺀다."""
    return [(m["n"], m.start("n"), m.end("n")) for pattern in _UNREAD for m in pattern.finditer(text)
            if not _is_product_word(m, names) and not any(start < m.end("n") and m.start("n") < end for start, end in spans)]


def unknown_noun(phrase: str, title: str, listed: frozenset) -> bool:
    """크기 표현 앞 절에 제품명·포장 말·추상어가 아닌 명사가 있는가 ("산삼을 담은"). 있으면 성분 후보로 남긴다."""
    known = " ".join([title.replace(" ", ""), *sorted(listed)])
    allowed = _NOT_SUBSTANCE | _ABSTRACT | {"원료", "제품", "국내산", "국산", "엄선"}
    words = [t.form for t in g._analyzer().tokenize(phrase) if t.tag in ("NNG", "NNP", "SL", "SH")]
    joined = "".join(words)
    return bool(words) and not all(w in allowed or w in known for w in words) and not (joined and joined in known)


def adjust(found: list, text: str, title: str = "", listed: frozenset = frozenset()) -> list:
    product_noun = (title.split() or [""])[-1]       # "진한 배즙"의 "배즙"은 성분이 아니라 제품 자체
    for c in found:
        if c.marker:
            continue
        head, tail = text[:c.start], text[c.end:]
        clause_start = max((m.end() for m in _CLAUSE.finditer(head)), default=0)
        clause_end = next((c.end + m.start() for m in _CLAUSE.finditer(tail)), len(text))
        clause = text[clause_start:clause_end]
        # 1) 질량·부피: 무엇의 함량인지 앞뒤 구조로 정한다
        if c.unit in ("mass", "volume") and not tail.lstrip().startswith("의"):
            noun, is_size = before_number(text, c.start)
            noun = noun or next((m[1] for p in _FILLED_WITH if (m := p.match(tail))), "")
            old = c.head.replace(" ", "")
            if noun:
                if product_noun.endswith(noun) and len(noun) >= 2 and noun not in listed:
                    c.head = ""
                elif not old.endswith(noun):      # 형태소가 잘려 꼬리만 남은 이름("…우슬추출복합물")은 원래 것을 둔다
                    c.head = noun
            elif is_size and not unknown_noun(text[clause_start:c.start], title, listed):
                c.head = ""
            if c.context_role == "" and _TOTAL_WORD.search(text[clause_start:c.start]):
                c.context_role = "total"
        # 2) 횟수에는 낱개 기준이 없다 ("2회 2정"의 "정"은 1회량이다)
        if c.unit == "회" and c.basis.startswith("unit:"):
            c.basis = ""
        if c.unit in _PERIODS and "동안" in c.head:      # "20일 동안 숙성"의 "동안숙성"은 성분이 아니다
            c.head = ""
        if c.unit == "회" and c.head in CONSUMABLE:      # "두 번 한 포"의 "포"는 다음 수치의 단위다
            c.head = ""
        if c.unit not in CONSUMABLE:
            continue
        # "구운 아몬드 20봉", "40개입 보리차": 개수 앞뒤의 제품명은 성분이 아니다
        named = c.head.replace(" ", "").removeprefix("입")
        if named and named not in listed and named in title.replace(" ", ""):
            c.head = ""
        # "두 번씩 두 정", "2회 1정": 횟수 바로 뒤의 낱개 수는 1회량
        if re.search(r"(?:회|번)\s*(?:씩)?\s*$", head[clause_start:]) and c.context_role in ("", "daily"):
            c.context_role = "per_dose"
        if _DAY.search(clause) and not _TIMES.search(clause) and (c.context_role == "total" or tail.startswith("씩")):
            c.context_role = "daily"
        # 3) 횟수 말과 함께 쓴 "N정씩"은 1회량
        if tail.startswith("씩") and _TIMES.search(text) and c.context_role in ("", "daily"):
            c.context_role = "per_dose"
        # 4) 같은 절에 하루·매일만 있고 횟수가 없는 여러 개는 하루 섭취량 주장이다 ("30포 모두 하루에 드세요")
        elif (c.context_role == "" and not c.basis and Decimal(c.value) > 1 and _DAY.search(clause)
              and not _TIMES.search(clause) and not _PACK_AFTER.match(tail) and not re.search(r"총\s*$", head)):
            c.context_role = "daily"
    # 5) "8.5mg을 1정에 담았다": 뒤에 온 "1정"은 앞 수치의 기준량이다
    for previous, c in zip(found, found[1:]):
        if (c.unit in CONSUMABLE and Decimal(c.value) == 1 and not c.marker and previous.unit in ("mass", "volume")
                and re.fullmatch(r"\s*(?:을|를|이|가)?\s*", text[previous.end:c.start]) and _REVERSE.match(text[c.end:])):
            c.marker = previous.basis = f"unit:{c.unit}"
    return found


@lru_cache(maxsize=1)
def materials() -> tuple:
    """식품원료 사전의 대표명·이명 (두 글자 이상)."""
    names = set()
    for line in DICTIONARY.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        names.add((row["RPRSNT_RAWMTRL_NM"] or "").strip())
        names.update(x.strip() for x in re.split(r"[,;/]", row["RAWMTRL_NCKNM"] or ""))
    return tuple(sorted(n for n in names if len(n) >= 2 and re.fullmatch(r"[가-힣]+", n)))


# 낱개·용량 표현과 나란히 놓은 다른 말 ("80ml 한 포와 산삼"). "…와 함께"는 뺀다
_BESIDE_PACK = re.compile(r"(?:한|1|\d)\s*(?:정|포|병|캔|봉|환|캡슐|스틱|팩|ml|mL|g|mg)\s*(?:와|과|랑|하고)\s+(?!함께)([가-힣]{2,})")


# 원료 사전(식품원료 A코드)에 없는 흔한 식품. grounding의 일상어 목록에도 원료가 될 수 있는 말로 적혀 있다
_COMMON_FOODS = ("우유", "벌꿀")
_DENIED = r"\s*(?:을|를|은|는|이|가)?\s*(?:(?:담|넣|함유하|들어가|포함하)지\s*(?:않|안)|없(?:는|이)|무첨가|미함유)"


def denied_own(text: str, listed: frozenset) -> list:
    """제품의 주원료를 담지 않았다고 말하는가 ("여주를 담지 않은")."""
    return [n for n in sorted(listed) if n and re.search(re.escape(n) + _DENIED, text)]


@lru_cache(maxsize=1)
def _automaton() -> tuple:
    """식품원료 이름을 한 번에 찾는 Aho-Corasick 표. 만든 뒤에는 읽기만 하므로 요청끼리 나눠 써도 된다."""
    goto, fail, out = [{}], [0], [()]
    for name in materials():
        node = 0
        for ch in name:
            child = goto[node].get(ch)
            if child is None:
                child = goto[node][ch] = len(goto)
                goto.append({})
                fail.append(0)
                out.append(())
            node = child
        out[node] = (name,)
    queue = deque(goto[0].values())
    while queue:
        node = queue.popleft()
        for ch, child in goto[node].items():
            queue.append(child)
            state = fail[node]
            while state and ch not in goto[state]:
                state = fail[state]
            fail[child] = goto[state].get(ch, 0)
            out[child] += out[fail[child]]
    return goto, fail, out


def materials_in(text: str) -> list:
    """글에 들어 있는 식품원료 이름 (materials()를 하나씩 `in`으로 찾는 것과 같은 결과)."""
    goto, fail, out = _automaton()
    found, node = set(), 0
    for ch in text:
        while node and ch not in goto[node]:
            node = fail[node]
        node = goto[node].get(ch, 0)
        if out[node]:
            found.update(out[node])
    return sorted(found)


def held_foreign(text: str, known: str, relation_of, listed: frozenset) -> list:
    found = [m[1] for m in _BESIDE_PACK.finditer(text) if m[1] not in known]
    found += denied_own(text, listed)
    for name in (*materials_in(text), *(food for food in _COMMON_FOODS if food in text)):
        if name in known:
            continue
        word = re.escape(name)
        for m in re.finditer(rf"(?<![가-힣]){word}(?={_HOLDS})", text):
            if relation_of(text, m.end()) == "contains":
                found.append(name)
                break
        else:
            if re.search(rf"(?<![가-힣]){word}(?=\s*(?:한|1)\s*(?:봉|팩|병|포|캔|스틱|박스)(?![가-힣]))", text) or re.search(
                    rf"(?:담은|구운|볶은|말린)\s*{word}(?=\s*(?:[.,!]|$))", text):
                found.append(name)
    return found
