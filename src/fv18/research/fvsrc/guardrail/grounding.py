"""추천 문구의 제품 주장을 확인된 제품 정보와 대조한다 (CP47). 형태소 분석(kiwipiepy, 검색 BM25와 같은 의존성)만 쓰고 모델을 부르지 않는다.

낱말 금지 목록이 아니라 자리를 본다. 제품에 무엇이 들었다·누가 권한다고 말하는 자리의 명사는 ① 제품 정보(제품명·주원료·
추가 제품 정보·확인된 제품 사실)에 있거나 ② 객관적 주장을 담지 않는 일상어(GENERIC)여야 한다.
  자리: 제품명·제형 낱말 바로 앞의 꾸밈말 / 담다·넣다·함유의 대상 / 추천·인정·고르다의 주체 / "~의 힘·효과" /
        "~과 함께" / "~ 같은 (제품)" / "~보다" / "~을 위한"
- 원료 자리(무엇으로 만들었다·무엇이 들었다)는 따로 본다 (CP49). 일상어여도 원료가 되는 말(우유·얼음)은 제품 정보에
  있어야 한다. 수치 검사와 별개라서 수치가 맞아도 원료 확인을 건너뛰지 않는다.
  자리: 담다·만들다류의 대상(갈아 만든 포함) / "~이 가득·듬뿍" / "30포에 담은 ~" / "한 포에 ~" / "~은 한 포에" / "원료는 ~"
- 문구의 모든 명사를 보면 정상 감성 문구의 절반 넘게 빠져서 자리로 좁혔다. 이 자리를 벗어난 주장과
  명사 없이 형용사·동사로만 한 주장("견줄 수 없는")은 보지 못한다.
- 추천 후보에만 쓰고 사용자가 쓴 접수·재심의 문구에는 쓰지 않는다.
- ungrounded_terms는 모든 명사를 본다. 뺀 정보를 모델에 보내는 사본에서 거를 때만 쓴다 (많이 걸러도 결과에 영향이 작다).
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache

# 객관적 주장을 담지 않는 일상어. 원료·성분·효능·수치·배수·인증·권위·유통 낱말은 넣지 않는다
GENERIC = frozenset("""
하루 아침 점심 낮 오후 오전 끝 초 말 잠깐 잠시 길 출근길 퇴근길 등굣길 하굣길 귀갓길 저녁 밤 새벽 오늘 내일 매일 일상 데일리 주말 휴일 평일 순간 시간 때 날 계절 봄 여름 가을 겨울 환절기 처음 시작 마무리
나 우리 가족 누구 모두 사람 분 당신 아이 부모 친구 선물 손님 이웃
집 댁 곳 어디 곁 속 안 앞 위 옆 식탁 주방 찬장 냉장고 책상 사무실 회사 학교 가방 주머니 여행 야외 캠핑 산책
출근 퇴근 업무 일 공부 운동 서류 확인 포장 배송 발송 주문
생활 습관 루틴 선택 방법 준비 만남 동행 휴식 여유 쉼 틈 시간대 티타임 타임 간식 식사 끼 끼니 후식 디저트 요리 음료 차
담백 상큼 새콤 달콤 고소 쌉쌀 쌉싸름 깔끔 촉촉 부드러움 함유 담음 맛 향 향기 풍미 식감 여운 온기 깊이 매력 느낌 기분 마음 정성 손길 즐거움 행복 미소 감성 분위기 취향 기호 입맛 입 목 코
물 우유 얼음 잔 컵 그릇 스푼 숟갈 숟가락 모금 한입 병 포 봉 봉지 알 개 번 회 가지 묶음 세트 구성 통
제품 식품 원료 재료 내용 정보 원산지 제조 섭취 함량 용량 중량 이름 그대로 자체 본연 모습 느낌 이야기
사용 활용 이용 보관 휴대 완성 다양 간편 편리 부담 자연 매력 프리미엄 스타일 아이템 리듬 밸런스 챙김 한 첫 작은 큰
어제 예전 자녀 어른 동료 연인 식구 부모님 전 후 중 동안 사이 무렵 명절 설 추석 연휴 생일 기념일 겨울밤 여름밤 한낮 바람 비 눈 햇살 하늘
거실 부엌 창가 공원 방 자리 나들이 수업 회의 독서 책 집들이 방문 대화 음미 쉼표 위안 머그 텀블러 접시 쟁반 상 밥상 한숨 잠 꿈
추억 웃음 사랑 설렘 크기 양
""".split())
# 건강기능식품 광고에서 분류 이름으로 쓰는 말
_HFF_WORDS = frozenset(("건강", "기능", "기능성", "식품", "건강기능식품"))
_UNITS = frozenset("g kg mg μg l ml cm mm".split())
# "1포당", "1병당"의 낱개 기준 낱말. 제품 주장이 아니다 (앞에 수가 있을 때만, CP48)
_PER_PACKAGE = frozenset("포당 병당 팩당 정당 알당 캡슐당 스틱당 잔당 봉당 캔당 티백당 파우치당".split())
_NOUN_TAGS = ("NNG", "NNP", "SL", "XPN", "XSN")
_PLAIN_SUFFIXES = frozenset("들 님 씩 째 적 류".split())  # 뜻을 더하지 않는 접미사. "산"(자연산)은 원산지 주장이라 본다
# 배수를 부르는 다른 말. 숫자가 없어도 비교 주장이므로 제품 정보에 같은 말이 있어야 한다
_MULTIPLIER = re.compile(r"곱절|갑절|더블|트리플|몇\s*배|몇\s*곱|(?<=[0-9한두세네])\s*곱(?![가-힣])|곱(?=으로|이나)|"
                         r"(?<![가-힣])배(?=로\s|나\s)|절반")


@lru_cache(maxsize=1)
def _analyzer():
    from kiwipiepy import Kiwi

    # The FV subprocess serializes requests and shares this model with claim markers.
    return Kiwi(num_workers=0)


def _squash(text: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]+", "", text.casefold())


def _words(text: str) -> list[list[tuple[str, str]]]:
    """붙어 있는 명사 형태소를 한 낱말로 묶는다: [[("산양","NNG"), ("삼","NNG")], ...]."""
    words: list[list[tuple[str, str]]] = []
    end = -1
    for token in _analyzer().tokenize(text):
        if not token.tag.startswith(_NOUN_TAGS):
            end = -1
            continue
        if words and token.start == end:
            words[-1].append((token.form, token.tag))
        else:
            words.append([(token.form, token.tag)])
        end = token.start + token.len
    return words


def has_new_multiplier(text: str, facts: Iterable[str]) -> bool:
    """곱절·갑절·더블·"몇 곱"처럼 배수를 말하는데 제품 정보에 그 말이 없다."""
    known = _squash(" ".join(facts))
    return any(_squash(match.group()) not in known for match in _MULTIPLIER.finditer(text))


def ungrounded_terms(text: str, facts: Iterable[str], *, health_functional: bool = False) -> list[str]:
    """제품 정보에도 일상어 목록에도 없는 명사 낱말."""
    values = [value for value in facts if isinstance(value, str) and value.strip()]
    joined = _squash(" ".join(values))
    allowed = GENERIC | (_HFF_WORDS if health_functional else frozenset())
    allowed = allowed | {form for value in values for word in _words(value) for form, _ in word}
    found = []
    for word in _words(text):
        surface = "".join(form for form, _ in word)
        if _squash(surface) in joined or surface in allowed or surface.casefold() in _UNITS:
            continue
        parts = [form for form, tag in word if not (tag.startswith("XSN") and form in _PLAIN_SUFFIXES)]
        if parts and all(form in allowed or form.casefold() in _UNITS for form in parts):
            continue
        found.append(surface)
    return found


# ---------- 자리 검사 (최종 검사) ----------

# 제품을 가리키는 제형·단위 낱말. 이 낱말과 제품명·주원료가 든 낱말 앞의 꾸밈말을 본다
_FORMS = frozenset("청 차 티 즙 환 정 액 진액 원액 농축액 엑기스 분말 캡슐 스틱 젤리 음료 식품 제품 에이드 라떼 알 포 병 통".split())
# 앞의 꾸밈말을 거슬러 가다 멈추는 때·곳 낱말 ("모닥불 옆 도라지차")
_PLACE_TIME = frozenset("옆 곁 앞 뒤 위 속 안 날 때 후 전 중 밤 아침 점심 저녁 오전 오후 새벽 시간 순간".split())
# 담겨 있다고 말하는 서술어. MATERIAL은 "~으로"가 재료를 뜻한다
_MATERIAL = frozenset("달이 만들 빚 담그 우려내 우리 채우 갈".split())
_CONTAINS = frozenset("담 담기 품 넣 섞 머금 입히 들어가 들".split()) | _MATERIAL
# 원료 자리에서는 일상어로 치지 않는 먹을거리. 물은 둔다
_EDIBLE = frozenset(("우유", "얼음"))
_CONSUME = frozenset("들 드시 마시 먹 즐기".split())  # "얼음을 넣어 드세요"는 먹는 법이지 원료가 아니다
_RAW_NOUNS = frozenset("원료 주원료 재료 원재료 성분".split())
_HEAPS = frozenset("가득 가득히 듬뿍 한가득".split())
_PACKS = frozenset("포 병 팩 정 알 캡슐 스틱 잔 봉 봉지 캔 티백 파우치 상자 박스 통 컵".split())
_CUPS = ("잔", "컵", "그릇")  # "찻잔 가득 번지는"의 그릇은 든 것이 아니라 담는 곳이다
_PHRASE_TAGS = ("MM", "SN", "NR", "NNB", "MAG", "XR", "XSA", "VA", "ETM", "JKG", "JC")  # 명사구 안에 낄 수 있는 것
_CONTAINS_NOUNS = frozenset("함유 첨가 배합 추출 농축 성분".split())
_POWER_NOUNS = frozenset("힘 기운 효능 효과 영양".split())
_ENDORSE_NOUNS = frozenset("추천 인정 보증 선정 권장 극찬 애용 선택 주목".split())
_ENDORSE_VERBS = frozenset("고르 권하 뽑".split())
_AND = frozenset("과 와 랑 이랑 하고".split())


def _units(text: str) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """(태그, 형태, 명사 형태소들). 붙어 있는 명사 형태소는 태그 N 하나로 묶는다."""
    units: list[tuple[str, str, list[tuple[str, str]]]] = []
    end = -1
    tokens = _analyzer().tokenize(text)
    for index, token in enumerate(tokens):
        # 외래어가 명사와 동사 조각으로 잘리는 일이 있다 ("프리바이오틱|스"). 어미 없는 동사 어간은 없으므로 앞 명사에 붙인다
        broken = (token.tag.startswith("V") and units and units[-1][0] == "N" and token.start == end
                  and not (index + 1 < len(tokens) and tokens[index + 1].tag.startswith(("E", "X", "V"))))
        if broken:
            units[-1] = ("N", units[-1][1] + token.form, [*units[-1][2], (token.form, "NNG")])
        elif token.tag.startswith(_NOUN_TAGS):
            if units and units[-1][0] == "N" and token.start == end:
                units[-1] = ("N", units[-1][1] + token.form, [*units[-1][2], (token.form, token.tag)])
            else:
                units.append(("N", token.form, [(token.form, token.tag)]))
        else:
            units.append((token.tag, token.form, []))
        end = token.start + token.len
    return units


def _before(units, i: int, *, particles: frozenset, adverbial: frozenset = frozenset(), stop: frozenset = frozenset(),
            chain: bool = False):
    """i 앞을 거슬러 가며 이어진 명사 자리를 모은다. 허용하지 않은 조사·어미·서술어를 만나면 멈춘다.
    chain이면 "갈아 만든"·"달여 담은"의 앞 동사를 건너뛴다."""
    found = []
    j = i
    while j > 0:
        j -= 1
        tag, form, _ = units[j]
        if chain and tag == "EC" and j and units[j - 1][0].startswith("V"):
            j -= 1
            continue
        if tag == "N":
            if form in stop:
                break
            found.append(j)
        elif not (tag in ("MAG", "MM", "SN", "NR", "NNB", "SP", "SC") or tag in particles
                  or (tag == "JKB" and form in adverbial)):
            break
    return found


def _phrase(units, i: int) -> tuple[list[int], int]:
    """i부터 이어진 명사구의 명사 번호와 그 뒤 첫 위치."""
    found = []
    while i < len(units) and (units[i][0] == "N" or units[i][0].startswith(_PHRASE_TAGS)):
        if units[i][0] == "N":
            found.append(i)
        i += 1
    return found, i


def _pack_locative(units, i: int) -> bool:
    """"30포에", "한 파우치에는", "1병당", "여주즙 한 병마다": i가 담는 그릇 낱말 + 에·당·마다."""
    tag, form, morphs = units[i]
    if tag == "N" and morphs and morphs[-1][0] == "당" and form[:-1] in _PACKS:
        return True
    if tag not in ("N", "NNB") or form not in _PACKS or i + 1 >= len(units):
        return False
    following = units[i + 1]
    return following[1] == "당" or (following[0] in ("JKB", "JX") and following[1] in ("에", "에는", "엔", "마다"))


def _material_positions(units) -> set[int]:
    """무엇으로 만들었다·무엇이 들었다고 말하는 자리의 명사 번호."""
    found: set[int] = set()
    ends = [i for i, (tag, _, _) in enumerate(units) if tag == "SF"]
    particles = frozenset(("JKO", "JC", "JX", "JKG", "JKS"))
    for i, (tag, form, morphs) in enumerate(units):
        following = units[i + 1] if i + 1 < len(units) else ("", "", [])
        end = next((e for e in ends if e > i), len(units))
        verb = tag.startswith(("VV", "VA"))
        if verb and form in _CONTAINS and (form != "들" or following[1] == "어"):
            # "드세요"는 동사 "드세다"로 읽히기도 해서 형태만 본다
            used = following[0] == "EC" and any(f in _CONSUME or f.startswith(("드세", "드시")) for _, f, _ in units[i + 2:end])
            if not used:
                passive = form in ("들", "들어가", "담기")
                content = _before(
                    units, i, particles=particles - (frozenset() if passive else frozenset(("JKS",))), chain=True,
                    adverbial=_AND | (frozenset(("으로", "로")) if form in _MATERIAL else frozenset()))
                # "얼음을 가득 채운 에이드"는 담아 내는 모습이다. "얼음으로 만든"은 원료다
                found.update(j for j in content if not (form == "채우" and units[j][1] == "얼음"))
            back = i - 1
            while back >= 0 and units[back][0] == "MAG":
                back -= 1
            # "30포에 담은 산삼": 목적어 없이 그릇에 담았다고 하면 뒤의 명사가 든 것이다
            if back >= 0 and units[back][0] == "JKB" and units[back][1] == "에" and following[0] == "ETM":
                found.update(_phrase(units, i + 2)[0])
        if tag == "MAG" and form in _HEAPS:
            found.update(j for j in _before(units, i, particles=particles, adverbial=frozenset(("으로", "로")))
                         if units[j][1] != "얼음" and not units[j][1].endswith(_CUPS))
        if _pack_locative(units, i):
            start = i + (1 if units[i][1].endswith("당") and len(units[i][1]) > 1 else 2)
            nouns, after = _phrase(units, start)
            if after >= len(units) or units[after][0] in ("SF", "SP", "SC", "EF", "VCP") or units[after][1] == "있":
                found.update(nouns)  # "한 파우치에 녹용", "1포당 산삼"
            # "산삼은 한 포에 80ml": 그릇 앞의 주제어·주어는 그릇에 든 것이다
            begin = next((e + 1 for e in reversed(ends) if e < i), 0)
            for j in range(begin, i):
                if units[j][0] in ("JX", "JKS") and units[j][1] in ("은", "는", "이", "가"):
                    found.update(_before(units, j, particles=frozenset(("JKG", "JC"))))
        if tag == "N" and morphs[-1][0] in _RAW_NOUNS and following[0] in ("JX", "JKS"):
            found.update(j for j in range(i + 2, end) if units[j][0] == "N")
    return found


def _claim_positions(units, names: tuple[str, ...]) -> set[int]:
    """주장 자리에 있는 명사 낱말의 번호."""
    checked: set[int] = set()
    for i, (tag, form, morphs) in enumerate(units):
        following = units[i + 1] if i + 1 < len(units) else ("", "", [])
        is_head = (tag == "N" and (form in _FORMS or any(name in _squash(form) for name in names))) or (
            tag == "NNB" and form in _FORMS)
        if is_head:
            checked.update(_before(units, i, particles=frozenset(("JKG",)), stop=_PLACE_TIME))
            if tag == "N":
                checked.add(i)  # 제품명에 붙여 쓴 낱말 ("산양삼도라지청")
        verb = tag.startswith(("VV", "VA"))
        if (verb and form in _CONTAINS) or (tag == "MAG" and form == "더" and following[0] == "XSV"):
            if form != "들" or following[1] == "어":  # "들"은 "들어 있다"일 때만
                passive = form in ("들", "들어가")
                checked.update(_before(
                    units, i, particles=frozenset(("JKO", "JC", "JX", "JKG", *(("JKS",) if passive else ()))),
                    adverbial=_AND | (frozenset(("으로", "로")) if form in _MATERIAL else frozenset())))
        last = morphs[-1][0] if morphs else ""
        if tag == "N" and last in _CONTAINS_NOUNS | _POWER_NOUNS:
            checked.update(_before(units, i, particles=frozenset(("JKG", "JKS", "JKO", "JC", "JX")), adverbial=_AND))
        if (tag == "N" and last in _ENDORSE_NOUNS) or (verb and form in _ENDORSE_VERBS):
            checked.update(_before(units, i, particles=frozenset(("JKS", "JX", "JKG", "JC")),
                                   adverbial=frozenset(("에서", "께서"))))
        if verb and form == "위하":
            checked.update(_before(units, i, particles=frozenset(("JKO", "JKG", "JC"))))
        if form in _AND and tag in ("JKB", "JC", "JX"):
            partner = units[i + 2] if following[1] == "함께" and i + 2 < len(units) else following
            if following[1] == "함께" or (partner[0] == "N" and any(name in _squash(partner[1]) for name in names)):
                checked.update(_before(units, i, particles=frozenset())[:1])
        if tag == "JKB" and form == "보다":  # "산삼보다 귀한"
            checked.update(_before(units, i, particles=frozenset())[:1])
        if tag == "VA" and form == "같" and any(t == "N" and any(n in _squash(f) for n in names)
                                                for t, f, _ in units[i + 1:i + 4]):
            checked.update(_before(units, i, particles=frozenset())[:1])
    return checked


def claim_terms(text: str, facts: Iterable[str], *, names: Iterable[str] = (),
                health_functional: bool = False) -> list[str]:
    """주장 자리의 명사 중 제품 정보에도 일상어 목록에도 없는 낱말. names는 제품명·주원료."""
    values = [value for value in facts if isinstance(value, str) and value.strip()]
    heads = tuple(sorted({_squash(part) for name in names if isinstance(name, str) for part in name.split()
                          if part not in GENERIC and len(_squash(part)) > 1}))
    units = _units(text)
    material = _material_positions(units)
    positions = _claim_positions(units, heads) | material
    if not positions:
        return []
    joined = _squash(" ".join(values))
    allowed = GENERIC | _FORMS | (_HFF_WORDS if health_functional else frozenset())
    fact_forms = {form for value in values for word in _words(value) for form, _ in word}
    strict = (allowed - _EDIBLE) | fact_forms
    allowed = allowed | fact_forms
    triggers = _CONTAINS_NOUNS | _POWER_NOUNS | _ENDORSE_NOUNS
    found = []
    for index in sorted(positions):
        _, surface, morphs = units[index]
        words = strict if index in material else allowed
        if _squash(surface) in joined or surface in words or surface.casefold() in _UNITS:
            continue
        if surface == "당" and index and units[index - 1][1] == "회":  # "회당 1정"
            continue
        if surface in _PER_PACKAGE and re.search(rf"(?:\d|(?<![가-힣])한)\s*{surface}", text):
            continue
        rest = surface
        for name in heads:  # 제품명·주원료를 뺀 나머지를 본다
            rest = rest.replace(name, " ")
        parts = [form for form, tag in morphs if form in rest and not (tag.startswith("XSN") and form in _PLAIN_SUFFIXES)]
        if all(form in words or form in triggers or form.casefold() in _UNITS for form in parts):
            continue
        found.append(surface)
    return found
