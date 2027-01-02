"""문구를 접수자가 등록한 제품 정보와 견준다. 규칙만 쓰고 모델도 형태소 분석기도 쓰지 않는다.

등록 정보는 접수자의 진술이다. 일치해도 확인된 사실이 아니며, 법무가 증빙을 확인해야 게시할 수 있다.
- MATCH     등록 정보와 일치한다 (미검증)
- MISSING   등록 정보에 없다
- CONFLICT  같은 항목이 다른 값으로 등록돼 있다
무엇인지 설명하지 못한 말은 unread에 남긴다. 받는 쪽은 unread가 있으면 일치로 보지 않는다.
효능·인증·순위 같은 말은 등록돼 있어도 일치로 보지 않는다. 공식 근거가 따로 필요하다.

Agent(src/guardrail/registered.py)와 백엔드(src/backend/app/reviews/registered.py)가 같은 파일을 쓴다.
백엔드는 Agent가 보낸 결과를 믿지 않고 저장된 제품 정보로 다시 읽는다. 두 파일이 같은지는 tests/test_registered_facts.py가 본다.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal

MATCH, MISSING, CONFLICT = "MATCH", "MISSING", "CONFLICT"

# 등록 정보로 뒷받침할 수 없는 말
_NEVER = re.compile(
    r"안전|무해|건강|효과|효능|면역|혈행|혈압|혈당|혈관|콜레스테롤|관절|연골|피로|소화|기침|감기|기관지|변비|배변|붓기|체중|체지방|다이어트|수면|숙면|당뇨|"
    r"염증|통증|숙취|기억력|집중력|체력|기력|활력|질병|질환|증상|체질|부작용|치료|예방|개선|완화|회복|억제|도움|해독|디톡스|항산화|노화|"
    r"인증|인정|특허|임상|논문|연구|의사|약사|전문가|병원|식약처|유기농|무농약|친환경|해썹|수상|최고|최초|최대|최상|최강|제일|가장|유일|완벽|기적|"
    r"보장|확실|무조건|반드시|절대|전혀|즉시|단숨|단번|훨씬|인기|후기|만족|추천")
_NEGATED = re.compile(r"아니|아닙|아님|없|않|못\s*(?:하|했)")

_NUMERALS = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10, "스무": 20}
_COUNTS = ("캡슐", "스틱", "봉지", "티백", "스푼", "숟갈", "회", "번", "개", "포", "봉", "병", "정", "팩", "캔", "알")
_AMOUNTS = {"kg": ("g", Decimal(1000)), "g": ("g", Decimal(1)), "mg": ("g", Decimal("0.001")), "μg": ("g", Decimal("0.000001")),
            "l": ("ml", Decimal(1000)), "ml": ("ml", Decimal(1)), "그램": ("g", Decimal(1)), "밀리리터": ("ml", Decimal(1)), "리터": ("ml", Decimal(1000))}
_TIMES = ("시간", "개월", "주일", "분", "초", "일", "주", "달", "년")
_UNIT = "|".join([*_COUNTS, *_TIMES, "kg", "mg", "μg", "ml", "g", "l", "그램", "밀리리터", "리터"])
_QUANTITY = re.compile(
    rf"(?<![\d.,A-Za-z가-힣])(?:(?P<n>\d+(?:,\d{{3}})*(?:\.\d+)?)|(?P<k>{'|'.join(_NUMERALS)})(?=\s))\s*(?P<u>{_UNIT})(?![A-Za-z])", re.I)
_DAILY = re.compile(r"(?<![가-힣])(?:하루(?:에|동안)?|매일|일일)(?=\s|$)")

_ORIGIN = re.compile(r"(?<![가-힣])(국산|국내산|한국산|수입산|[가-힣]{2,5}산)(?=(?:입니다|이에요|의|인|을|으로|이고|이며|이|은|만)?(?:\W|$))")
_NOT_ORIGIN = ("생산", "계산", "자산", "재산", "동산", "등산", "우산", "유산")
_COUNTRY = ("국내|대한민국|한국|중국|미국|일본|독일|프랑스|이탈리아|스페인|그리스|영국|네덜란드|벨기에|덴마크|노르웨이|스위스|오스트리아|폴란드|러시아|우크라이나|튀르키예|터키|이란|이집트|"
            "베트남|태국|대만|필리핀|말레이시아|인도네시아|인도|미얀마|우즈베키스탄|호주|뉴질랜드|캐나다|멕시코|브라질|칠레|페루|에콰도르|콜롬비아|아르헨티나|가나|케냐|에티오피아")
_ORIGIN_OF = re.compile(rf"(?<![가-힣])원산지\s{{0,3}}(?:는|은|가|이)?\s{{0,3}}[:：]?\s{{0,3}}({_COUNTRY}|[가-힣]{{1,5}}산)(?=산?(?:입니다|이에요|예요|이고|이며)?(?:\W|$))산?")
_MADE_IN = re.compile(
    rf"(?<![가-힣])(?:(?:제조국|제조지|생산국)\s{{0,3}}(?:는|은|가|이)?\s{{0,3}}[:：]?\s{{0,3}}"
    rf"(?P<label>{_COUNTRY})(?:산)?(?=(?:입니다|이에요|예요|이고|이며)?(?:\W|$))"
    rf"|(?P<country>{_COUNTRY})(?:\s{{0,3}}(?P<site>공장|시설|현지))?(?:에서)?\s{{0,3}}"
    r"(?P<method>(?:(?!재배|수확|기르|길러|키워)(?:직접|소량|[가-힣]{0,24}(?:껏|히|게|여|아|어|워|와|려|해))\s{1,3}){0,3})"
    r"(?:(?:제조|생산)(?:한|하는|했다|했습니다|하였습니다|합니다|하여|해요|해|된|됩니다|되었습니다)?"
    r"|만든|만드는|만듭니다|만들(?:었습니다|었어요|어요|어|고)?)(?=\W|$))")
_ANY_COUNTRY = re.compile(rf"(?<![가-힣])({_COUNTRY})(?:에서|의)?(?=\s|$)")
_MAKING = re.compile(r"제조|생산|만[들든드]")
_FACT = re.compile(r"무\s?(?:첨가|설탕|가당|방부제|색소|카페인)|수제|천연|저온\s?(?:추출|착즙|압착)|직접\s?(?:재배|수확)")

# 제품의 사실을 말하지 않는 말. 부류만 적고 문구나 제품 이름은 담지 않는다
_CASE = r"(?:을|를|이|가|은|는|의|과|와|도|에|로|으로|에서|만|까지|처럼|부터|하고|이나|나|한|인|입니다|이에요|예요)?"
_TASTE = (r"(?:새콤달콤|달콤|새콤|상큼|고소|구수|바삭|아삭|쫄깃|촉촉|담백|깔끔|산뜻|상쾌|향긋|은은|달달|짭조름|쌉싸름|쌉쌀|알싸|시원|따뜻|따끈|포근|느긋|간편|간단|편안|소중|넉넉|풋풋|특별|든든|간소|단정|잔잔)"
          r"(?:한|하고|하게|히|함(?:을|이)?|해요|합니다)?")
_TASTE_VERB = r"(?:부드럽|부드러|싱그러|향기로|즐거|여유로|가벼|가볍|쉬|쉽|편|깊|진|좋|고마|반가)(?:운|워|게|고|이|은|한|하게|하고|은데)?"
_SENSES = r"(?:맛|단맛|향|향기|풍미|식감|여운|온기|느낌|기분|내음|마음|매력|즐거움|행복|설렘|여유|기쁨|상큼함|상쾌함|달콤함|고소함|바삭함|구수함|간편함|싱그러움|부드러움)"
_DAILY_LIFE = r"(?:하루|매일|오늘|아침|점심|저녁|오후|오전|밤|주말|휴일|일상|순간|시간|식탁|간식|입안|입|속|가득|선물|가족|친구|이웃|선택|한\s?(?:잔|모금|입))"
_DOING = (r"(?:즐기|즐겨|즐길|만나|챙기|챙겨|드시|드세|드실|먹|마시|마셔|맛보|맛봐|나누|나눠|나눌|함께하|함께해|느끼|느껴|누리|누려|건네|전하|전해|선물하|선물해|곁들이|곁들여|퍼지|더하|더해|섭취하|음용)"
          r"(?:는|고|며|거나|세요|요|기|어|는데|보세요|기에|기 좋은|은|는데요)?(?:\s?보세요)?")
_PLAIN = r"(?:보세요|좋은|함께|바로|그대로|언제나|부담|없이|톡톡|살짝|듬뿍|정성껏|정성스레|정성|다시|더|그리고|또는|및|총|각|씩|구성|구성한|개별|포장|제품|식품|음용)"
_HOLDING = r"(?:담은|담아|담아낸|담긴|담았습니다|담았어요|담|채운|채워|만든|만들어|완성한|더한|넣은|넣어|우린|들어간|들어)"
_CASUAL = re.compile(rf"(?:{_TASTE}|{_TASTE_VERB}|{_SENSES}{_CASE}|{_DAILY_LIFE}{_CASE}|{_DOING}|{_PLAIN}{_CASE}|{_HOLDING})")
_HELD = re.compile(_HOLDING)
_KINDS = ("잼", "청", "즙", "차", "환", "죽", "떡", "꿀", "칩", "묵", "면", "빵")
_PARTICLE = re.compile(r"(?:입니다|이에요|예요|으로|에서|에는|까지|부터|처럼|하고|씩|을|를|이|가|은|는|의|과|와|도|에|로|만)$")

_WHEN = r"(?:오늘(?!\s?하루)|어제|방금|갓|막|금방|새벽|아침|점심|저녁|밤|매일|날마다|당일)(?:\s?(?:새벽|아침|저녁|밤))?(?:에|마다)?"      # 만든 때를 말하면 신선함에 대한 새 주장이다
_PERCENT = re.compile(r"(?<![\d.,~\-–])(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:%|퍼센트)")
_BOUND = re.compile(r"(약|최대|최소|무려)\s*$"), re.compile(r"(?:이|가|을|를|보다)?\s*(이상|이하|미만|초과|내외|안팎|이내|까지|가까이|더(?![한해했하])|추가|증가|감소|할인|넘|높|낮|줄|늘)")
_SHARE_BOUNDS = {"", "이상", "이하", "미만", "초과", "내외", "안팎", "이내", "까지", "가까이", "넘"}
_FACT_NEGATED = re.compile(r"(?<![가-힣])안\s+(?:넣|사용|쓰|씀|만들|만듦|제조|생산|함유)")
_SHARE = r"\s{0,3}(?:의\s{0,3})?(?:(?:함유량|함유율|함량|비율|배합비)\s{0,3})?(?:은|는|이|가|을|를)?\s{0,3}[:：(]?\s{0,3}"      # "레몬과즙 함량은 12%"에서 원료와 수치를 잇는 말
_MODIFIER = re.compile(r"(?:한|운|은|는|던|된|린|인|친|낸|든|에|에서|을|를|로)$")
_COMMON = re.compile(r"(?:주?원료|원재료|재료|제품|농산물|원산지|함유|사용|담)")      # 어느 원료인지 말하지 않는 말
_MADE_WHEN = re.compile(rf"(?<![가-힣]){_WHEN}\s+(?:[가-힣]+(?:게|히)\s+)*{_HOLDING}(?=\W|$)")

_TAKEN = re.compile(r"(?:씩|을|를|만)?\s*(?:하루|매일|드세|드시|드실|섭취|복용|음용|먹|마시|마셔)")
_DISTRIBUTIVE_INTAKE = re.compile(
    r"(?:을|를|만)?\s*(?:(?:한\s*번에|한꺼번에|[가-힣]+(?:게|히))\s+)*"
    r"(?:하루|매일|드세|드시|드실|섭취|복용|음용|먹|마시|마셔|즐[기겨])")
_TOTAL_BASIS = re.compile(r"(?<![가-힣])(?:총(?:\s*(?:내용량|중량|용량|량))?|전체\s*(?:내용량|중량|용량)|내용량)(?:은|이)?\s*$")
_PACK_UNITS = {"포", "팩", "봉", "병", "캔", "스틱", "티백", "캡슐", "정"}
_CONVENIENCE = re.compile(r"(?<!\w)언제\s+어디서나(?=\s|[,.!?]|$)")
_SERVING = re.compile(r"(?<!\w)(?P<side>[가-힣]+?)(?:에(?:도)?\s+(?P<taste>잘\s+어울리(?:는|어요))|\s+(?P<topping>토핑으로)(?=\s+즐[기겨]))(?=\W|$)")
_CONTAINS = re.compile(r"(?:을|를|이|가)?\s*(?:원료(?:를|로)?\s*)?(?:함유(?:한|하고|합니다)?|사용(?:한|하고|합니다))(?=\W|$)")

EVIDENCE = {"PRODUCT_FEATURE": "품목제조보고서나 표시사항", "INTAKE_METHOD": "표시사항의 섭취·조리 방법", "MAIN_INGREDIENT": "품목제조보고서나 원료 배합 자료",
            "ORIGIN_MANUFACTURING": "원산지 증명이나 제조 공정 기록", "NAME": "품목제조보고서의 제품명"}


@dataclass
class Product:
    title: str = ""
    ingredients: tuple[str, ...] = ()
    info: dict[str, str] = field(default_factory=dict)      # NeededInfoCode → 등록한 글. 내용량은 PRODUCT_FEATURE로 넣는다
    general: bool = True
    own_copy: str = ""                                      # 접수한 광고. 제품을 부르는 이름을 볼 때만 쓴다


@dataclass
class Statement:
    span: tuple[int, int]
    text: str
    relation: str
    needed: str                 # 어느 등록 정보에 대한 말인가 (NeededInfoCode 또는 NAME)
    registered: str = ""        # 일치하거나 어긋난 등록 정보의 글
    number: bool = False


@dataclass
class Reading:
    statements: list[Statement]
    unread: list[tuple[int, int]]

    @property
    def clean(self) -> bool:
        """모든 말이 등록 정보와 일치하거나 제품 사실이 아닌 말이다."""
        return not self.unread and all(s.relation == MATCH for s in self.statements)


def product_of(title, ingredients, info, *, category="GENERAL_FOOD", net_weight=None, shelf_life=None, own_copy="", skipped=()) -> Product:
    kept = {k: v for k, v in (info or {}).items() if isinstance(v, str) and v.strip() and k not in set(skipped)}
    extra = [v for v in (net_weight and f"내용량 {net_weight}", shelf_life and f"소비기한 {shelf_life}") if v]
    if extra:
        kept["PRODUCT_FEATURE"] = ". ".join([*([kept["PRODUCT_FEATURE"]] if "PRODUCT_FEATURE" in kept else []), *extra])
    return Product(title or "", tuple(i for i in ingredients or () if i and i.strip()), kept, category == "GENERAL_FOOD", own_copy or "")


def _jamo(word: str) -> str:
    return unicodedata.normalize("NFD", word)


def same_word(a: str, b: str) -> bool:
    """활용만 다른 같은 낱말인가 ("달인"과 "달였습니다"). 앞 글자만 같은 다른 낱말("달콤한")은 아니다."""
    bare = lambda w: w if len(_PARTICLE.sub("", w)) < 2 else _PARTICLE.sub("", w)      # "볶은"의 "은"은 조사가 아니다
    if (_PARTICLE.sub("", a) or a) == (_PARTICLE.sub("", b) or b):
        return True
    a, b = bare(a), bare(b)
    if a == b:
        return True
    x, y = _jamo(a), _jamo(b)
    n = next((i for i, (p, q) in enumerate(zip(x, y)) if p != q), min(len(x), len(y)))
    if n >= min(len(x), len(y)):
        return n >= 4 and abs(len(a) - len(b)) <= 3
    vowel = lambda c: "\u1161" <= c <= "\u1175"
    return n >= 4 and len(a) <= 5 and _verbal(a) and _verbal(b) or n == 3 and vowel(x[n]) and vowel(y[n]) and _verbal(a) and _verbal(b)


def _verbal(word: str) -> bool:
    """용언의 활용형처럼 끝나는가. 이름씨끼리는 앞이 같아도 다른 말이다 ("여주"와 "여름")."""
    last = _jamo(word[-1])
    return bool(re.search(r"(?:니다|세요|어요|아요|해요|여|어|아|워|와|고|서|며|게|낸|거나)$", word)) or last[-1] in "\u11ab\u11b7\u11af"      # ㄴ ㅁ ㄹ


def _sentences(info: dict[str, str]) -> list[tuple[str, str]]:
    return [(code, part.strip()) for code, value in info.items()
            for part in re.split(r"(?<!\d)[.,;!\n]|[.,;](?!\d)|(?<=고)\s", value) if part.strip() and not _NEGATED.search(part)]


@dataclass
class _Amount:
    span: tuple[int, int]
    value: Decimal
    unit: str
    kind: str                   # amount · count · time
    raw: str


def _amounts(text: str) -> list[_Amount]:
    out = []
    for m in _QUANTITY.finditer(text):
        unit = m["u"].lower()
        value = Decimal(m["n"].replace(",", "")) if m["n"] else Decimal(_NUMERALS[m["k"]])
        tail = text[m.end():m.end() + 1]
        if unit in ("일", "주", "달", "분", "정", "개", "번", "회", "포", "봉", "병", "알") and re.match(r"[가-힣]", tail) \
                and not re.match(r"(?:씩|에|을|를|이|가|은|는|의|으로|로|과|와|도|당|마다|만|동안|입니다|이에요|예요|구성|들이)", text[m.end():]):
            continue            # "한 정성", "두 분위기"
        if unit in _AMOUNTS:
            base, scale = _AMOUNTS[unit]
            out.append(_Amount(m.span(), value * scale, base, "amount", m.group()))
        else:
            unit = {"번": "회", "봉지": "봉", "숟갈": "스푼", "주일": "주"}.get(unit, unit)
            out.append(_Amount(m.span(), value, unit, "time" if unit in _TIMES else "count", m.group()))
    return out


def _between(text: str, a: int, b: int) -> str:
    return text[a:b]


def _distributive_packs(text: str, amounts: list[_Amount]):
    """Separate a per-pack amount from the number of packs in a bundle."""
    for i, (amount, count) in enumerate(zip(amounts, amounts[1:])):
        if (amount.kind != "amount" or count.kind != "count" or count.unit not in _PACK_UNITS
                or not re.fullmatch(r"\s*씩\s*", text[amount.span[1]:count.span[0]])):
            continue
        previous = amounts[i - 1] if i else None
        single = previous if previous and previous.kind == "count" and not text[previous.span[1]:amount.span[0]].strip() else None
        yield single, amount, count


def _stated_pack(feature: str):
    """Read an explicit unit-size and bundle from one registration field."""
    declared = {}
    totals = set()
    for part in re.split(r"(?<!\d)[.!;\n]|[.!;](?!\d)", feature):
        part = part.strip()
        if not part or re.fullmatch(r"개별\s*포장|소비기한\s+(?:제조일(?:로부터)?\s*)?\d+\s*(?:년|개월|일)|소비기한\s+\d{4}-\d{2}-\d{2}", part):
            continue
        amounts = _amounts(part)
        if len(amounts) == 1:
            total = amounts[0]
            if (total.kind == "amount" and _TOTAL_BASIS.fullmatch(part[:total.span[0]])
                    and not part[total.span[1]:].strip()):
                totals.add((total.unit, total.value))
                continue
        if len(amounts) != 3:
            return None, ""
        single, size, bundle = amounts
        if (single.kind == bundle.kind == "count" and single.value == 1 and single.unit == bundle.unit
                and single.unit in _PACK_UNITS and size.kind == "amount" and bundle.value > 1
                and not part[:single.span[0]].strip()
                and not part[single.span[1]:size.span[0]].strip()
                and re.fullmatch(r"\s*,\s*", part[size.span[1]:bundle.span[0]])
                and re.fullmatch(r"\s*(?:구성|세트|묶음)?\s*", part[bundle.span[1]:])):
            declared.setdefault((single.unit, size.unit, size.value, bundle.value), part)
        else:
            return None, ""
    if len(declared) != 1:
        return None, ""
    pack, source = next(iter(declared.items()))
    _, unit, size, count = pack
    return (pack, source) if totals <= {(unit, size * count)} else (None, "")


def _doses(text: str, amounts: list[_Amount], names=()) -> list[tuple[int, int, tuple, tuple]]:
    """(시작, 끝, 앞, 뒤): "하루 한 포", "1일 1회 1캡슐"의 이웃한 짝. 하루를 말하지 않은 포장 수량은 섭취량이 아니다."""
    day = ("일", Decimal(1))
    marks = [(m.start(), m.end(), day) for m in _DAILY.finditer(text)]
    marks += [(*a.span, day if a.kind == "time" and a.unit == "일" and a.value == 1 else (a.unit, a.value)) for a in amounts
              if a.kind == "count" or a.kind == "time" and a.unit == "일" and a.value == 1]
    marks.sort()
    out = []
    for i, (start, end, what) in enumerate(marks[:-1]):
        nxt = marks[i + 1]
        gap = text[end:nxt[0]]
        chained = what == day or what[0] == "회" and out and out[-1][1] == end or what[0] == "회" and nxt[2][0] in ("캡슐", "정", "포", "알", "스푼", "봉", "팩")
        if chained and nxt[2] != day and not re.search(r"[,.!?;]", gap) and not any(n and n in gap for n in names) and len(gap.split()) <= 3:
            out.append((start, nxt[1], what, nxt[2]))
        elif nxt[2] == day and what != day and gap.strip() in ("씩", "") and what[0] != "회":      # "한 포씩 매일"
            out.append((start, nxt[1], day, what))
    return out


def _words(text: str, mask: set[int]) -> list[tuple[int, int]]:
    out, start = [], None
    for i, c in enumerate(text + " "):
        inside = i < len(text) and i not in mask and (c.isalnum() or c == "%")
        if inside and start is None:
            start = i
        elif not inside and start is not None:
            out.append((start, i))
            start = None
    return out


@dataclass
class _Share:
    """등록한 백분율 하나. "국산 콩 60%"면 target 콩, origin 국산이다."""
    code: str
    part: str
    target: str
    origin: str
    value: Decimal
    bound: tuple[str, str]


def _place(word: str) -> str:
    """나라를 부르는 여러 말을 하나로 ("국내산"·"한국산"·"대한민국" → "국산")."""
    word = word if word in ("국산",) else word.removesuffix("산")
    return "국산" if word in ("국산", "국내", "한국", "대한민국") else word


def _at(names) -> str:
    return "|".join(r"\s*".join(map(re.escape, n.split())) for n in sorted({n.strip() for n in names if n and n.strip()}, key=len, reverse=True))


def _bound(text: str, a: int, b: int) -> tuple[str, str]:
    before, after = _BOUND[0].search(text[:a]), _BOUND[1].match(text[b:])
    return before[1] if before else "", after[1] if after else ""


def _shares(sources, ingredients) -> list[_Share]:
    """등록한 글에서 무엇이 몇 %인지 읽는다. 무엇의 비율인지 알 수 없으면 넣지 않는다."""
    out = []
    for code, part in sources:
        if _FACT_NEGATED.search(part):
            continue
        for m in _PERCENT.finditer(part):
            value, bound = Decimal(m[1].replace(",", "")), _bound(part, *m.span())
            if not 0 <= value <= 100 or bound[1] not in _SHARE_BOUNDS:
                continue
            seg = re.split(r"[,.!?;/·|)\n]|%|퍼센트", part[:m.start()].rstrip().rstrip("(:："))[-1]
            words: list[str] = []
            for w in reversed(re.sub(r"(?:함유량|함유율|함량|비율|배합비)\s*(?:은|는|이|가)?\s*$", "", seg).split()):
                stem = re.sub(r"(?:은|는|이|가|을|를|와|과|의)$", "", w)
                if not words and stem in ingredients:
                    w = stem
                if w not in ingredients and (re.search(r"\d", w) or words and _CASUAL.fullmatch(w) or _MODIFIER.search(w) or stem != w and stem in ingredients or _COMMON.match(w)):
                    break
                words.insert(0, w)
            if not words:               # "12% 레몬과즙", "100% 국산 콩"
                after = re.match(r"\s*(?:의|짜리)?\s*((?:[가-힣]{1,5}산\s+)?)([가-힣A-Za-z]+)", part[m.end():])
                if not after or _PERCENT.match(part[m.end() + after.end():].lstrip()) or _CASUAL.fullmatch(after[2]) or _COMMON.match(after[2]):
                    continue
                name = after[2] if after[2] in ingredients else _PARTICLE.sub("", after[2]) or after[2]
                words = [*after[1].split(), name]
            at = next((i for i in (0, -1) if len(words) > 1 and _ORIGIN.fullmatch(words[i])), None)      # "국산 콩 60%", "콩 국산 60%"
            origin = _place(words.pop(at)) if at is not None else ""
            if words and not any(_ORIGIN.fullmatch(w) for w in words):
                out.append(_Share(code, part, " ".join(words), origin, value, bound))
    return out


def _stands_alone(before: str, things: str, title: str) -> bool:
    """앞에 다른 원료가 이어져 함께 읽히지 않는가 ("설탕과 레몬과즙 12%", "설탕, 레몬과즙 12%")."""
    before = before.rstrip(" \t")
    if not before or before[-1] in ".!?\n":
        return True
    if before[-1] in ",·/&+(:：":
        return not (things and re.search(rf"(?<![가-힣A-Za-z0-9])(?:{things})$", before[:-1].rstrip()))
    word = before.split()[-1]
    if word in ("및", "또는", "그리고", "각", "각각") or things and re.search(rf"(?:^|\W)(?:{things})(?:와|과|하고|이랑|랑|의)?$", word):
        return False
    return bool(re.search(r"[\d%]", word) or word in title.split() or _ORIGIN.fullmatch(word) or _CASUAL.fullmatch(word) or _MODIFIER.search(word))


def _share_of(text: str, m, share: _Share, shares: list[_Share], things: str, title: str) -> tuple[str, int, int] | None:
    """문구의 백분율이 등록한 그 원료에 붙어 있으면 (관계, 시작, 끝). 법무가 무엇의 비율인지 볼 수 있게 원료 이름까지 묶는다. 다른 원료거나 무엇의 비율인지 모르면 None."""
    a, b, name = m.start(), m.end(), _at([share.target])
    low = _BOUND[0].search(text[:a])
    front = re.search(rf"(?<![가-힣A-Za-z0-9])({name})(?:\s+([가-힣]{{1,5}}산))?{_SHARE}$", text[:low.start() if low else a])
    if front:
        if not _stands_alone(text[:front.start()], things, title):
            return None
        other = re.match(rf"의\s+({things})(?={_CASE}(?:\W|$))", text[b:])
        if other and other[1] != share.target:      # "카카오매스 35%의 버터"
            return None
        near, start, end = [front[2]] if front[2] else text[:front.start()].split()[-1:], front.start(1), b
    else:
        if not _stands_alone(text[:a], things, title):
            return None
        back = re.match(rf"\s*(?:의|짜리)?\s*((?:[가-힣]{{1,5}}산\s+)?)({name})({_CASE})(?=\W|$)", text[b:])
        if not back:
            return None
        rest = text[b + back.end():]
        if re.match(r"\s*[:(]?\s*\d[\d.,]*\s*(?:%|퍼센트)", rest) or not back[3] and things and re.match(rf"\s+(?:{things})(?=\W|$)", rest):
            return None
        near, start, end = back[1].split() or text[:a].split()[-1:], a, b + back.end(2)
    origin = _place(near[0]) if near and _ORIGIN.fullmatch(near[0]) else ""
    same = share.value == Decimal(m[1].replace(",", "")) and share.bound == _bound(text, a, b)
    alternatives = {(s.value, s.bound) for s in shares if s.target == share.target and s.origin == share.origin}
    same = same and len(alternatives) == 1
    if origin:                          # 원산지가 없이 등록됐으면 원산지는 원산지 검사가 본다
        same = same and share.origin in ("", origin)
    elif share.origin:                  # "국산 콩 60%, 중국산 콩 40%"를 "콩 60%"라고 하면 나머지를 숨긴다
        same = same and len({s.origin for s in shares if s.target == share.target}) == 1
    return (MATCH if same else CONFLICT), start, end


@dataclass
class _Origin:
    span: tuple[int, int]
    place: str
    explicit: bool              # "원산지"라고 적었다


@dataclass
class _Manufacture:
    span: tuple[int, int]
    place: str
    site: str
    method: str
    target: str


def _manufacture_target(text: str, end: int, names: str, title: str) -> str:
    """A manufacturing verb can describe a following ingredient rather than the advertised product."""
    after = text[end:]
    if not names or (title and re.match(rf"\s+{_at([title])}{_CASE}(?:\W|$)", after)):
        return ""
    match = re.match(rf"\s+({names}){_CASE}(?:\W|$)", after)
    return "".join(match[1].split()) if match else ""


def _origins(text: str, names: str, title: str = "") -> tuple[list[_Origin], list[_Manufacture]]:
    """(원산지를 말한 자리, 만든 나라를 말한 자리). 둘은 서로의 근거가 되지 않는다."""
    made = [_Manufacture(m.span(), _place(m["label"] or m["country"]), m["site"] or "",
                         " ".join((m["method"] or "").split()), _manufacture_target(text, m.end(), names, title))
            for m in _MADE_IN.finditer(text)]
    used = {i for claim in made for i in range(*claim.span)}
    out = []
    for pattern, explicit in ((_ORIGIN_OF, True), (_ORIGIN, False), (re.compile(rf"(?<![가-힣])({_COUNTRY})(?=\s+(?:{names}){_CASE}(?:\W|$))") if names else None, False)):
        for m in pattern.finditer(text) if pattern else ():
            span = m.span() if explicit else m.span(1)
            if not set(range(*span)) & used and not m[1].endswith(_NOT_ORIGIN):
                out.append(_Origin(span, _place(m[1]), explicit))
                used.update(range(*span))
    return sorted(out, key=lambda o: o.span), made


def _stated_origins(said, product: Product) -> list[tuple[str, str, str, tuple[str, ...] | None]]:
    """등록한 원산지: (code, 글, 나라, 어느 원료인가). 글이 원료를 밝히지 않았으면 None이다."""
    out = []
    names = _at(product.ingredients)
    ingredient = re.compile(rf"(?<!\w)(?:{names})(?={_CASE}(?:\W|$))") if names else None
    for code, part in said:
        if _FACT_NEGATED.search(part):
            continue
        found, _ = _origins(part, names)
        spots = [(m.start(), m.group()) for m in ingredient.finditer(part)] if ingredient else []
        for n, o in enumerate(found):
            if len(found) > 1:          # "국산 보리와 중국산 콩", "보리 국산 콩 중국산"
                ahead, behind = any(x < found[0].span[0] for x, _ in spots), any(x >= found[-1].span[1] for x, _ in spots)
                low, high = ((found[n - 1].span[1] if n else 0, o.span[0]) if ahead else
                             (o.span[1], found[n + 1].span[0] if n + 1 < len(found) else len(part)))
                target = () if ahead and behind else tuple(i for x, i in spots if low <= x < high)
            else:
                target = tuple(i for _, i in spots) or None
                if target is None:      # 접수한 주원료에 없는 이름 ("국내산 검은깨")
                    word = re.match(r"\s*([가-힣A-Za-z]{2,})", part[o.span[1]:]) or re.search(r"([가-힣A-Za-z]+)\s*[:(]?\s*$", part[:o.span[0]])
                    name = word and (_PARTICLE.sub("", word[1]) or word[1])
                    if name and not (_COMMON.match(name) or _CASUAL.fullmatch(name) or name in ("입니다", "이에요")):
                        target = (name,)
            out.append((code, part, o.place, target))
    return out


def _origin_target(text: str, o: _Origin, spots: list[tuple[int, int]], titles=()) -> str:
    """문구의 원산지가 가리키는 이름. 앞뒤 어느 쪽인지 알 수 없으면 빈 글이다."""
    a, b = o.span
    for x, y in reversed([s for s in spots if s[1] <= a]):
        link = re.fullmatch(r"\s*(?:의|은|는|이|가)?\s*([(:：]?)\s*", text[y:a])
        if not link:
            break
        following = text[b:].lstrip()
        ends = text[b:b + 1] in (")", "]") if link[1] == "(" else (
            re.match(r"(?:입니다|이에요|예요|을|으로|이고|이며)?\s*(?:$|[,.!?·/\n)])|(?:입니다|이에요|예요|을|으로|이고|이며)(?=\s)", text[b:])
            or _PERCENT.match(following))
        if not (ends or o.explicit):
            break
        joined = re.search(r"(?:\s*(?:와|과|하고|랑|및)\s*|[ \t]*[,·/&+][ \t]*|[ \t]+)$", text[:x])
        if joined and any(z == joined.start() for w, z in spots if (w, z) not in titles):      # "검은깨와 보리 국내산"
            return ""
        return text[x:y]
    return next((text[x:y] for x, y in spots if x >= b and not re.search(r"[가-힣]{2,}\s", text[b:x])), "")


def read(text: str, product: Product, settled=()) -> Reading:
    """settled: 공식 근거가 이미 확인한 자리. 등록 정보와 다시 견주지 않는다."""
    done = {i for a, b in settled for i in range(a, b)}
    said = _sentences(product.info)
    fact_sources = [(code, part) for code, part in said if code in ("PRODUCT_FEATURE", "MAIN_INGREDIENT", "ORIGIN_MANUFACTURING")]
    statements: list[Statement] = []
    mask = set(done)
    title = product.title.strip()
    last = title.split()[-1] if title else ""
    names = sorted({n for n in (title, title.replace(" ", ""), *(w for w in title.split() if len(w) > 1 and not _PERCENT.search(w))) if n}, key=len, reverse=True)
    juice = title[:-1] if product.general and title.endswith("즙") and title[:-1] in product.ingredients else ""
    if juice:
        names.insert(0, f"{juice} 음료")
    if last and len(last) > 1 and last.endswith(_KINDS):
        names += [last[-1]]

    def put(a: int, b: int, relation: str, needed: str, registered: str = "", number: bool = False) -> None:
        if not set(range(a, b)) <= done:
            statements.append(Statement((a, b), text[a:b], relation, needed, registered, number))
        mask.update(range(a, b))

    named: list[tuple[int, int]] = []           # 제품을 부르는 자리
    for name in names:
        for m in re.finditer(rf"(?<![가-힣A-Za-z0-9]){re.escape(name)}(?={_CASE}(?:\W|$))", text):
            if not any(a < m.end() and m.start() < b for a, b in named):
                named.append(m.span())
    if juice:
        # The drink is the product; the ingredient and its inclusion stay visible to the reader.
        named += [m.span(1) for m in re.finditer(rf"(?<!\w){re.escape(juice)}(?:을|를)\s+담은\s+(음료)(?={_CASE}(?:\W|$))", text)]
    held: list[tuple[int, int]] = []            # 등록한 원료를 부르는 자리
    for m in re.finditer(r"(?<![가-힣])한\s(?:잔|모금|입|숟갈)(?=" + _CASE + r"(?:\W|$))", text):
        mask.update(range(*m.span()))
    for name in sorted(product.ingredients, key=len, reverse=True):
        for m in re.finditer(rf"(?<![가-힣A-Za-z0-9]){re.escape(name)}(?={_CASE}(?:\W|$))", text):
            if not any(a < m.end() and m.start() < b for a, b in [*named, *held]):
                held.append(m.span())
    for a, b in [*named, *held]:
        mask.update(range(a, b))
    for match in _CONVENIENCE.finditer(text):
        mask.update(range(*match.span()))
    serving = product.info.get("INTAKE_METHOD", "").strip()
    for match in _SERVING.finditer(text):
        side = re.escape(match["side"])
        # The whole field is needed: sentence splitting can detach a restriction from the instruction.
        if not _NEVER.search(match["side"]) and re.fullmatch(
                rf"(?:그대로\s+드시거나\s+)?{side}에\s+(?:뿌려|얹어|올려)\s+(?:드세요|먹어\s+보세요|즐겨\s+보세요)[.!]?",
                serving):
            modifier = match.span("taste" if match["taste"] else "topping")
            side_end = match.start() + len(text[match.start():modifier[0]].rstrip())
            put(match.start(), side_end, MATCH, "INTAKE_METHOD", serving)
            mask.update(range(*modifier))

    # 수치
    mine = _amounts(text)
    known = [(code, part, a) for code, part in said for a in _amounts(part)]
    called = [n for n in names if len(n) > 1]
    known_doses = [(code, part, d[2], d[3]) for code, part in said for d in _doses(part, _amounts(part), called)]
    dosed: set[int] = set()
    for start, end, before, after in _doses(text, mine, called):
        same = next(((c, p) for c, p, x, y in known_doses if (x, y) == (before, after)), None)
        other = next(((c, p) for c, p, x, y in known_doses if x == before and before[0] == "일" or c == "INTAKE_METHOD"), None)
        put(start, end, MATCH if same else CONFLICT if other else MISSING, "INTAKE_METHOD", (same or other or ("", ""))[1], True)
        dosed.update(range(start, end))
    feature = product.info.get("PRODUCT_FEATURE", "")
    registered_pack, pack_source = _stated_pack(feature)
    for single, amount, count in _distributive_packs(text, mine):
        start, end = (single or amount).span[0], count.span[1]
        if dosed.intersection(range(start, end)):
            continue
        link = (count.unit, amount.unit, amount.value, count.value)
        same = (registered_pack == link and (single is None or (single.unit, single.value) == (count.unit, 1))
                and not _of_something_else(text, amount, product, named, held)
                and not re.search(r"총\s*$", text[:start]))
        intake = bool(_DISTRIBUTIVE_INTAKE.match(text[end:]))
        put(start, end, MATCH if same and not intake else CONFLICT if registered_pack and not intake else MISSING,
            "INTAKE_METHOD" if intake else "PRODUCT_FEATURE", pack_source if not intake else "", True)
        dosed.update(range(start, end))
    packs = {(a.unit, a.value) for _, _, a in known if a.kind == "count"}
    for q in mine:
        if set(range(*q.span)) <= dosed:
            continue
        span = q.span
        same = next(((c, p, a) for c, p, a in known if (a.kind, a.unit, a.value) == (q.kind, q.unit, q.value)), None)
        if q.kind == "amount":
            prefix = text[:q.span[0]]
            if registered_pack and (total := _TOTAL_BASIS.search(prefix)):
                _, size_unit, pack_size, pack_count = registered_pack
                span = (total.start(), q.span[1])
                same = ("PRODUCT_FEATURE", pack_source, q) if (q.unit, q.value) == (size_unit, pack_size * pack_count) else None
            elif same is None and re.search(r"총\s*$", prefix):      # Existing total rule when a pack was not parsed.
                for c, p, a in known:
                    if a.kind == "amount" and a.unit == q.unit and any(a.value * n == q.value for _, n in packs if n > 1) \
                            and len({x.value for _, _, x in known if x.kind == "amount" and x.unit == q.unit}) == 1:
                        same = (c, p, a)
        if same and q.kind == "amount" and _of_something_else(text, q, product, named, held):
            same = None
        if same and q.kind == "time" and not _same_neighbour(text, q, same[1], same[2], [*named, *held]):
            same = None
        if q.kind == "count" and (not same or same[0] != "INTAKE_METHOD") and _TAKEN.match(text[q.span[1]:]):      # "30포 드세요": 포장 수량이 등록돼 있어도 섭취량은 새 주장이다
            put(*q.span, MISSING, "INTAKE_METHOD", number=True)
            continue
        if same is None and q.kind == "count" and q.value == 1 and not q.raw[0].isdigit() and not text[q.span[1]:].startswith("씩"):      # "모과청 한 숟갈", "웃음 한 번": 양을 재는 말이 아니다
            mask.update(range(*q.span))
            continue
        code = "INTAKE_METHOD" if q.unit in ("회", "스푼") else "PRODUCT_FEATURE"
        other = next((p for _, p, a in known if a.kind == q.kind and (a.kind != "count" or a.unit == q.unit)), "")
        put(*span, MATCH if same else CONFLICT if other else MISSING, same[0] if same else code, same[1] if same else other, True)
    # A percentage may cover the same text as an origin. Verify both independently.
    origin_mask = mask.copy()
    shares = _shares([*fact_sources, *(("MAIN_INGREDIENT", i) for i in product.ingredients), ("NAME", title)], product.ingredients)
    things = _at([*product.ingredients, *(s.target for s in shares)])
    for m in _PERCENT.finditer(text):           # 어느 원료의 비율인지까지 같아야 한다
        if set(range(*m.span())) & mask:
            continue
        found = [(s, *hit) for s in shares if (hit := _share_of(text, m, s, shares, things, title))]
        best = next((f for f in found if f[1] == MATCH), found[0] if found else None)
        if best:
            put(best[2], best[3], best[1], best[0].code, best[0].part, True)
        else:
            put(*m.span(), MISSING, "PRODUCT_FEATURE", number=True)
    for m in re.finditer(r"\d[\d,.]*\s*[%가-힣A-Za-z]*", text):          # 읽지 못한 숫자
        if not set(range(*m.span())) & mask:
            put(*m.span(), MISSING, "PRODUCT_FEATURE", number=True)

    # 원산지와 제조국. 어느 원료의 원산지인지도 맞아야 하고, 만든 나라는 원산지의 근거가 아니다
    stated = _stated_origins(fact_sources, product)
    called_names = _at([*product.ingredients, *(t for *_, ts in stated for t in ts or ())])
    spots = sorted([*named, *held])
    if called_names:
        for m in re.finditer(rf"(?<![가-힣A-Za-z0-9])(?:{called_names})(?={_CASE}(?:\W|$))", text):
            if not any(a < m.end() and m.start() < b for a, b in spots):
                spots = sorted([*spots, m.span()])
    origins, made = _origins(text, called_names, title)
    for o in origins:
        if set(range(*o.span)) & origin_mask:
            continue
        target = _origin_target(text, o, spots, named)
        if len(product.ingredients) == 1 and target == title:
            ingredient = product.ingredients[0]
            if any(title == ingredient + kind for kind in _KINDS):
                target = ingredient

        def fits(part: str, whose) -> bool:
            if whose is not None:
                return any("".join(i.split()) == "".join(target.split()) for i in whose)
            return not [i for i in product.ingredients if i in part]
        same = next(((c, p) for c, p, place, whose in stated if place == o.place and target and fits(p, whose)), None)
        other = next((p for _, p, place, _ in stated), "")
        put(*o.span, MATCH if same else CONFLICT if other else MISSING, "ORIGIN_MANUFACTURING", (same or ("", other))[1])
    factories = [(part, factory) for _, part in fact_sources if not _FACT_NEGATED.search(part)
                 for factory in _origins(part, called_names, title)[1]]
    for claim in made:
        if set(range(*claim.span)) & origin_mask:
            continue
        same = next((part for part, factory in factories
                     if factory.place == claim.place and factory.target == claim.target and (not claim.site or factory.site == claim.site)
                     and (not claim.method or factory.method == claim.method)
                     and not _NEVER.search(claim.method)), None)
        put(*claim.span, MATCH if same else CONFLICT if factories else MISSING, "ORIGIN_MANUFACTURING",
            same or (factories[0][0] if factories else ""))

    # 무첨가·수제처럼 정해진 사실 표현
    for m in _FACT.finditer(text):
        if set(range(*m.span())) & mask:
            continue
        key = re.sub(r"\s", "", m.group())
        same = next(((c, p) for c, p in said if key in re.sub(r"\s", "", p)), None)
        needed = "ORIGIN_MANUFACTURING" if re.match("수제|저온|직접", key) else "PRODUCT_FEATURE"
        put(*m.span(), MATCH if same else MISSING, same[0] if same else needed, same[1] if same else "")

    # 남은 말: 등록한 글에 있는 말, 등록한 원료를 담았다는 말, 사실이 아닌 말
    words, unread = _words(text, mask), []
    matched: list[tuple[int, int, str, str]] = []
    for a, b in words:
        word = text[a:b]
        glued = a > 0 and (a - 1) in mask and (text[a - 1].isalnum() or text[a - 1] == "%") or a > 1 and text[a - 1] in ")]" and (a - 2) in mask
        if glued and re.fullmatch(_CASE + r"(?:씩|당|마다|들이)?" + _CASE, word):
            continue
        if _NEVER.search(word):
            if not (word == "건강기능식품" and not product.general):
                unread.append((a, b))
            continue
        if word == "맛있게":
            continue
        country = _ANY_COUNTRY.match(text, a)
        if country:                     # "국내 공장": 나라와 이어진 말이 한 글에 함께 등록돼 있어야 한다
            following = re.match(r"\s*([가-힣]+)", text[b:])
            found = next(((c, p) for c, p in fact_sources if following and any(
                _place(k[1]) == _place(country[1])
                and (recorded := re.match(r"\s*([가-힣]+)", p[k.end():]))
                and same_word(following[1], recorded[1]) for k in _ANY_COUNTRY.finditer(p))), None)
            if not found:
                unread.append((a, b))
                continue
        else:
            found = next(((c, p) for c, p in said for w in re.findall(r"[가-힣A-Za-z]+", p) if same_word(word, w)), None)
        if not found and _MAKING.match(word):
            found = next(((c, p) for c, p in said if _MAKING.search(p) and c == "ORIGIN_MANUFACTURING"), None)
        if not found and any(same_word(word, w) and _verbal(w) for w in title.split()):       # "구운 아몬드" → "구워낸"
            found = ("NAME", title)
        if found and not _CASUAL.fullmatch(word) and _about(text, a, b, found[1], product, held):
            matched.append((a, b, *found))
        elif _CASUAL.fullmatch(word):
            continue
        elif product.general and last and len(last) > 1 and word.startswith(last) and len(word) - len(last) <= 2 and word in product.own_copy:
            put(a, b, MATCH, "NAME", title)
        else:
            unread.append((a, b))
    unread += [m.span() for m in _MADE_WHEN.finditer(text)]
    made_spans = {claim.span for claim in made}
    for a, b, code, part in [*matched, *((*s.span, s.needed, s.registered) for s in statements if s.relation == MATCH and s.span in made_spans)]:
        before = re.split(r"[,.!?]", text[:a])[-1]
        if code != "INTAKE_METHOD" and (_verbal(text[a:b]) or (a, b) in made_spans) and re.search(rf"(?<![가-힣]){_WHEN}(?=\s|$)", before) and not re.search(_WHEN, part):
            unread.append((a, b))
    for a, b, code, part in matched:            # 이어진 말은 한 주장으로 묶는다
        prev = statements[-1] if statements else None
        if prev and prev.relation == MATCH and prev.registered == part and not prev.number and prev.span[1] < a and not text[prev.span[1]:a].strip():
            statements[-1] = Statement((prev.span[0], b), text[prev.span[0]:b], MATCH, code, part)
        else:
            put(a, b, MATCH, code, part)
    for a, b in held:                           # 원료를 부르기만 한 것은 새 주장이 아니다
        contains = _CONTAINS.match(text[b:])
        after = (contains
                 or re.match(rf"(?:을|를|으로|로|이|가)?\s*(?:원료(?:의|를|로)?\s*)?(?:(?:와|과|하고)\s*[가-힣]+(?:을|를|으로|로)\s*)?({_HELD.pattern})(?=\W|$)", text[b:])
                 or re.match(r"\s*원료(?:의|를|로)?(?=\W|$)", text[b:]))
        if after:
            if contains and re.search(rf"(?<![가-힣]){_WHEN}(?:부터|까지|에도|에는|도|만)?\s+(?:[가-힣]+(?:게|히|껏)\s+)*$", text[:a]):
                unread.append((a, b))
                continue
            put(a, b + after.end(), MATCH, "MAIN_INGREDIENT", ", ".join(product.ingredients))
            unread = [(x, y) for x, y in unread if not (b <= x and y <= b + after.end())]
    statements.sort(key=lambda s: s.span)
    return Reading(statements, unread)


def _of_something_else(text: str, q: _Amount, product: Product, named, held) -> bool:
    """용량이 제품이 아니라 원료의 양으로 읽히는가 ("여주 80ml", "80ml의 여주"). 여러 봉에 담긴 양으로 읽혀도 그렇다("20봉에 25g")."""
    before, after = text[:q.span[0]].rstrip(), text[q.span[1]:]
    bare = re.sub(r"(?:\d+|한)\s*(?:포|봉지?|병|팩|개|스틱|캔)\s*$", "", before).rstrip()      # "도라지 1병 500g"
    if any(b in (len(before), len(bare)) for _, b in held):
        return True
    if any(b == len(before) and re.search(r"(?:포|봉지?|병|팩|개|스틱|캔)(?:에|당)$", text[:a].rstrip()) for a, b in named):      # "1봉에 아몬드 25g"
        return True
    follow = re.match(r"(?:의|짜리)?\s*", after)
    if any(a == q.span[1] + follow.end() for a, _ in held):
        return True
    return bool(re.search(r"(?<!\d)(?!1\D)\d+\s*(?:포|봉|병|팩|개|정|캡슐|스틱|캔)(?:에|당)(?:는)?$", before))


def _neighbours(text: str, span: tuple[int, int], names) -> tuple[str, str]:
    skip = {i for a, b in names for i in range(a, b)}
    words = [text[a:b] for a, b in _words(text[:span[0]], skip) if not _CASUAL.fullmatch(text[a:b])]
    offset = span[1]
    after = [text[offset + a:offset + b] for a, b in _words(text[offset:], {i - offset for i in skip if i >= offset}) if not _CASUAL.fullmatch(text[offset + a:offset + b])]
    after = [w for w in after if not re.fullmatch(_CASE + "|동안|뒤에?|후에?|간", w)]
    return words[-1] if words else "", after[0] if after else ""


def _same_neighbour(text: str, q: _Amount, part: str, known: _Amount, names) -> bool:
    """걸린 시간은 등록한 글과 같은 일에 붙어야 한다 ("8시간 달인" ↔ "8시간 달였습니다")."""
    mine, theirs = _neighbours(text, q.span, names), _neighbours(part, known.span, ())
    return any(a and b and same_word(a, b) for a, b in zip(mine, theirs))


def _about(text: str, a: int, b: int, part: str, product: Product, held) -> bool:
    """등록한 글이 다른 원료를 두고 한 말이면 이 원료의 말이 아니다."""
    theirs = [i for i in product.ingredients if i in part]
    if len(product.ingredients) < 2 or not theirs:
        return True
    near = [text[x:y] for x, y in held if x >= b and not re.search(r"[,.!?]", text[b:x])][:1] or [text[x:y] for x, y in held if y <= a and not re.search(r"[,.!?]", text[y:a])][-1:]
    return not near or near[0] in theirs


def problems(reading: Reading) -> list[dict]:
    """최종 검사 결과 형식 {code, neededInfo, conflict} (supervisor/suggestion_info.py). 불일치면 conflict가 True다."""
    out: list[dict] = []
    for s in reading.statements:
        if s.relation != MATCH:
            row = {"code": "NEW_NUMBER" if s.number else "NEW_FACT", "neededInfo": s.needed, "conflict": s.relation == CONFLICT}
            if row not in out:
                out.append(row)
    return out
