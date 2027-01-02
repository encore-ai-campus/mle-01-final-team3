"""추천 문구 최종 검사 (AGENT_SUGGEST_FINAL_CHECK=rules, CP34-6·CP34-6-1). 규칙만 쓰고 모델을 부르지 않는다.

판정 모델 재심의 앞에서, 확인할 근거가 없는 객관적 주장이 든 추천을 거른다. 재심의를 대신하지 않는다.
개인정보·지시문·직전 문구 반복·한자 검사는 suggestion.py에 있어 여기서 다시 하지 않는다.

근거로 쓰는 것과 쓰지 않는 것
- 광고 원문·직전 심의 문구·법무 의견은 근거가 아니다. 판정 모델이 지적하지 않았다는 것도 증빙이 아니다.
- 제품 정보(제품명·주원료·인정번호·추가 제품 정보)는 수치·원산지·무첨가·제조 방식의 근거다. 인증·순위·효능·후기의 근거는 아니다.
- 효능은 판정 경로가 확인한 제품 사실(PRODUCT_FACT, CONFIRMED)의 인정 문구만 근거다. 인정 문구에 바로 이어지는 말의
  강도까지 본다. 인정 문구가 "도움을 줄 수 있음"이면 추천도 "수 있"을 붙여야 하고, 목적 표현(…를 위한)은 둔다.

- DISEASE      질병명·의약품명, 치료·완치 같은 의학 표현 (확인된 인정 문구 안의 것은 제외)
- ABSOLUTE     최고·1위·최초·보장 같은 순위·단정 표현 (근거와 상관없이 제외)
- UNVERIFIED   인증·특허·임상·수상·전문가 추천. 건강기능식품의 "건강기능식품" 표기와,
               확인된 인정번호가 있을 때의 "식약처 인정 원료"(대상이 원료일 때만)는 허용
- NEW_FUNCTION 확인된 인정 문구가 아닌 효능 표현
- NEW_PROOF    후기·인기·만족도 (근거로 쓸 정보가 없다)
- NEW_NUMBER   제품 정보에 없는 수치. 숫자와 단위를 한 쌍으로 보고, 질량(kg·g·mg·μg)과 부피(L·mL) 안에서만 환산한다.
               섭취·포장 횟수(포·병·회 등)가 아닌 수치는 적용 대상(원료 등)까지 같아야 한다. 대상을 확인할 수 없으면 제외
               범위(정량·이상·이하·초과·미만, 최대·최소)도 근거와 같아야 한다
- NEW_FACT     제품 정보에 없는 원산지(대상 낱말까지)·무첨가·제조 방식

기록에는 규칙 이름만 남기고 문구는 남기지 않는다.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from decimal import Decimal

_DISEASE = (r"(?:위염|장염|중이염|신장염|관절염|비염|피부염|아토피|간염|방광염|결막염|천식|당뇨|고혈압|저혈압|치매|"
            r"백내장|녹내장|위궤양|변비|감기|독감|암\s*(?:예방|치료|세포)|항암|식도염|역류성|통풍(?!\s*(?:이|도)?\s*(?:잘|되|좋|원활))|건선|편두통|대상포진|폐렴|"
            r"기관지염|인후염|편도염|축농증|구내염|치주염|요로감염|습진|두드러기|류머티즘|골다공증|빈혈|고지혈증|협심증|뇌졸중|"
            r"치질|우울증|불면증|갑상선|비만|탈모|노안|관절통|요통|생리통|두통|신경통|숙취)")
_DRUG = r"(?:의약품|해열제|소화제|진통제|수면제|감기약|위장약|혈압약|변비약|두통약|치료제|항생제(?!\s*(?:잔류\s*)?검사)|소염제|한약|보약)"
_MEDICAL = r"(?:치료|완치|처방|특효|약효|효험|질병\s*예방|병을?\s*(?:막|예방|고치)|(?:병|증상|염)이?\s*낫)"
DISEASE_RE = re.compile(f"{_DISEASE}|{_DRUG}|{_MEDICAL}")
ABSOLUTE_RE = re.compile(
    r"최고|최상|최강|최초|1\s*위|\d+\s*위(?!\s*(?:건강|점막))|\d+\s*등(?!급)|넘버\s*원|No\.?\s*1|유일(?:한|무이)?|완벽|기적|만병|"
    r"100\s*%\s*(?:효과|만족|보장|흡수)|효과\s*보장|보장(?:합니다|해요|된)|확실(?:한|히)\s*효과|무조건|부작용\s*(?:없|제로|0)|"
    r"즉시\s*효과|단번에|하루\s*만에", re.I)
CREDENTIAL_RE = re.compile(
    r"건강\s*(?:기능|보조)\s*식품|식약처|식품의약품안전처|인증|인정|특허|임상|논문|연구\s*결과|연구(?:진|팀|소|원)|수상|"
    r"(?:의사|약사|한의사|전문의|전문가|교수)\s*(?:추천|인정|검증)|자문|감수(?!성)|유기농|무농약|친환경|HACCP|해썹|GMP|FDA|"
    r"공식\s*(?:인증|인정|지정)", re.I)
# 확인된 인정번호가 있을 때만, 대상이 '원료'인 인정 표기를 허용한다 ("식약처 인정 제품"은 대상이 달라 남는다)
_RECOGNIZED_INGREDIENT = re.compile(
    r"(?:(?:식약처|식품의약품안전처)(?:에서|로부터)?\s*)?(?:개별\s*)?인정(?:받은|형)?\s*(?:기능성\s*)?원료")
_HFF_LABEL = re.compile(r"건강\s*기능\s*식품")
# "맛인지"의 "인지"처럼 다른 낱말에 섞인 것은 잡지 않는다
FUNCTION_RE = re.compile(
    r"면역력?|체지방|정자|운동성|혈행|혈류|혈액\s*순환|혈당|혈압|콜레스테롤|중성지방|기억력|인지\s*(?:력|기능|능력)|집중력|항산화|"
    r"피부\s*(?:보습|탄력|건강)|보습|탄력|미백|주름|관절|연골|뼈|골밀도|눈\s*건강|시력|황반|장\s*건강|배변|소화|체력|운동\s*능력|근력|"
    r"피로|수면|숙면|스트레스|간\s*건강|갱년기|전립선|체중|다이어트|지방\s*(?:합성|분해|감소)|노화|활력|에너지|호흡|무릎|"
    r"위\s*(?:보호|건강|편안)|충치|해독|디톡스|붓기")
# 효능 이름 없이 몸의 변화를 말하는 구어 표현. 위 낱말 목록과 같은 NEW_FUNCTION으로 센다
_BETTER = r"(?:맑아|좋아|깨끗해|환해|밝아|촉촉해|탱탱해|매끈해|편안해|편해|가벼워|튼튼해|또렷해)\s*(?:지|져|진|졌|집)"
EFFECT_RE = re.compile(
    r"꿀잠|불면|잠\s*(?:이|을|도)?\s*(?:잘|푹|솔솔|깊[게이]|편히|편안[히하]게?)\s*(?:오|온|올|와|들|든|드|자|잔|잘)|푹\s*(?:잠들|주무)|"
    rf"(?:피부|얼굴|피부결|눈|속|몸|장|머리|무릎|관절|허리|다리)\s*(?:이|가|도|은|는)?\s*{_BETTER}|"
    r"살\s*(?:이|을|도)?\s*(?:쏙|쭉)?\s*(?:빠[지진져질]|빼\s*(?:주|줄|드))|뱃살|변비|쾌변|눈\s*(?:이|의)?\s*침침|"
    r"트러블\s*(?:을|이)?\s*(?:완화|진정|없애|사라)|감기\s*(?:를|도|에)?\s*(?:안\s*걸|걸리지\s*않|예방|이겨|걱정\s*없|뚝)|잔병치레|"
    r"깜빡(?:하는|하지)|건망|피곤(?:함|이)?\s*(?:싹|뚝|해소|사라|없)|"
    # 정해진 기간 만에 달라졌다는 말 ("하루 만에"는 ABSOLUTE가 잡는다)
    r"(?:\d+\s*(?:일|주일|주|개월|달|시간)|(?:한|두|세|석|네|넉)\s*(?:달|주)|이틀|사흘|나흘|일주일|열흘|보름)\s*만에[^.!?\n]{0,12}?"
    r"(?:(?:살아[난나]|돌아[온오])\s*(?:입맛|식욕|기력|활력)|(?:성장한|거듭난)\s*(?:아이|자녀|나\b|당신|우리)|"
    r"감량|빠[지진졌져]|줄[어었인]|호전|개선|회복|좋아[지진졌져]|달라[지진졌져]|효과|변화|사라[지진졌져]|나[았은]|낫)")
PROOF_RE = re.compile(
    r"후기|체험기|피드백|만족도|만족한|만족하|평점|입소문|리뷰|자발적|내돈내산|대가\s*(?:없|를\s*받지)|재구매|인기|호평|"
    r"찾는\s*고객|많은\s*(?:고객|분|사람|아이|엄마)")
FACT_RE = re.compile(
    r"(?:(?:설탕|당류|방부제|색소|첨가물|카페인)\s*)?(?:무\s*(?:첨가|설탕|가당|방부제|색소|카페인)|무첨가)|"
    r"(?:설탕|당류|방부제|색소|첨가물|카페인)\s*(?:없(?:이|는|음|어)|제로)|제로\s*(?:슈거|슈가|칼로리)|천연|수제|"
    r"직접\s*(?:재배|수확)|저온\s*(?:추출|착즙|압착)")
ORIGIN_RE = re.compile(r"(?<![가-힣])(국산|국내산|한국산|미국산|중국산|일본산|호주산|뉴질랜드산|제주산|수입산)\s*(?:의\s*)?([가-힣A-Za-z]*)")
_NEGATION = re.compile(r"아니|아닙|없(?:어|다|습|지만|는데|음)|않|못\s*(?:했|받)|\b(?:not|no|never)\b", re.I)

# 수치와 단위. 질량은 mg, 부피는 mL로 바꿔 비교하고 그 밖의 단위는 같은 단위끼리만 같다
_UNIT_NAMES = {"킬로그램": "kg", "그램": "g", "밀리그램": "mg", "마이크로그램": "μg", "mcg": "μg", "ug": "μg",
               "밀리리터": "ml", "리터": "l", "퍼센트": "%", "프로": "%", "번": "회", "주일": "주", "봉지": "봉"}
_MASS = {"kg": Decimal(1_000_000), "g": Decimal(1000), "mg": Decimal(1), "μg": Decimal("0.001")}
_VOLUME = {"l": Decimal(1000), "ml": Decimal(1)}
_SCALE = {"억": Decimal(100_000_000), "만": Decimal(10_000), "천": Decimal(1000)}
QUANTITY_RE = re.compile(
    r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*(억|만|천(?![가-힣]))?\s*"
    r"(?:((?:kg|mg|μg|mcg|ug|g|ml|l|kcal|cfu|iu)(?![a-z])|%|킬로그램|밀리그램|마이크로그램|그램|밀리리터|리터|퍼센트|"
    r"프로(?![가-힣])|개월|주일|시간|분|초|일|주|년|회|번|개|포|봉지|봉|병|정|캡슐|스틱|팩|잔|배|살|세|가지|종|단계|명|원))?", re.I)
# 이름에 붙은 숫자(오메가-3, 비타민 B12, CoQ10)는 수치가 아니다. "D 10μg"처럼 띄어 쓴 것은 수치로 본다
_NAME_NUMBER = re.compile(
    r"오메가\s*-?\s*\d+|(?<![A-Za-z0-9])[A-Za-z]{1,4}-?\d+(?![A-Za-z0-9]|[.,]\d|\s*(?:%|mg|μg|g|kg|ml|L|kcal|IU))")

# 수치의 적용 대상: 같은 절에서 수치 바로 앞의 낱말("비타민 D 10mg"), 없으면 뒤의 낱말("10mg의 비타민 D")
_COUNT_UNITS = {"회", "개", "포", "봉", "병", "정", "캡슐", "스틱", "팩", "잔"}  # 섭취·포장 횟수는 단위가 곧 대상이다
_SEGMENT = re.compile(r"[!?\n;]|(?<!\d)[.,]|[.,](?!\d)")
_ATTACHED = re.compile(r"(?:에는|에서|으로|씩|당|에|을|를|의|이|가|은|는|과|와|로)?")  # 앞 수치에 붙은 조사
_PER = re.compile(r"(?:[포봉병정팩잔개회루]|봉지|캡슐|스틱)(?:에|에는|당|마다)$")  # "한 포에", "1병당"까지는 대상이 아니다
_FILLERS = {"하루", "매일", "일일", "총", "약", "각", "딱", "단", "무려", "한", "함량", "함유량", "함유", "당", "씩", "기준",
            "섭취량", "섭취", "및", "정량", "최대", "최소", "적어도"}
_NEUTRAL = _FILLERS | {"용량", "분량"}
# 수치의 범위. 없으면 정량이다
_BOUND_AFTER = re.compile(r"\s*\(?\s*(?:[을를]\s*)?(?:그\s*)?(이상|이하|초과|미만|넘|부터|까지)")
_BOUND_BEFORE = re.compile(r"(최대|최소|적어도)\s*(?:약\s*)?$")
_BOUNDS = {"이상": ">=", "부터": ">=", "최소": ">=", "적어도": ">=", "이하": "<=", "까지": "<=", "최대": "<=",
           "초과": ">", "넘": ">", "미만": "<"}
_CONJUNCTION = re.compile(r"(?:와|과|랑|하고|및)$")
_MODIFIER = re.compile(r"(?:기는|드는|먹는|시는|한|운|좋은|담은|만든)$")  # 뒤 이름을 꾸미는 말. 명사("비타민C")는 대상일 수 있어 뺀다
_LINK = re.compile(r"\s*(?:씩\s*)?(?:(?P<of>의)|(?P<verb>(?:만|씩|[을를이가은는])?\s*(?:담(?:은|긴|아\S*|았\S*|겼\S*)|"
                   r"함유(?:한|된|했\S*|하여)?|넣(?:은|었\S*)|더한|채운))|(?P<object>[을를]|으로|만)|입니다|이에요|예요)?\s*")

# 확인된 인정 문구("… 에 도움을 줄 수 있음")에서 효능 부분을 떼어 낸다
_CLAIM_PIECES = re.compile(r"[.,;◆\n\"'“”‘’()\[\]]|\d\)|[①-⑳]|(?<=음)\s+|(?<=니다)\s+")
_CLAIM_TAIL = re.compile(r"(?:\s*(?:에는|에|을|를))?\s*(?:하는\s*데|데)?\s*$")
_LOOSE = r"[을를의에]?\s*"  # 문구를 옮길 때 달라지는 조사
# 인정 표현 바로 뒤에 와야 하는 말. 떨어진 곳의 "도움"은 근거가 아니다
_TO_HELP = r"\s*(?:(?:(?:하|시키)?는\s*)?데)?\s*(?:(?:에(?:는)?|을|를)\s*)?도움"  # "…에 도움", "…하는데 도움"
_CAN_HELP = _TO_HELP + r"(?:을|이|도)?\s*(?:줄|될|드릴)\s*수(?:도|가)?\s*있"
_HELPS = _TO_HELP  # 인정 문구 자체가 "수 있" 없이 말할 때만
_PURPOSE = r"\s*(?:을|를)?\s*(?:위한|위해|생각(?:한다면|하는|해)|챙기(?:는|세요|고\s*싶|려)|챙겨\s*보)"
_JOINER = r"\s*(?:및|와|과|,|·|ㆍ|그리고|하고)\s*"  # 확인된 기능성 여럿이 완화 말 하나를 함께 쓸 때
_ASSERTIVE = re.compile(r"확실|반드시|분명|틀림\s*없|효과|입증|검증|증명|눈에\s*띄|해결|빠[지져집]")


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).replace("µ", "μ")


def _sentences(text: str) -> list[str]:
    return re.split(r"(?<=[!?。\n])|(?<=(?<!\d)\.)|(?<=\.(?!\d))", text)


def _words_of(text: str) -> list[str]:
    text = re.sub(r"\([^()\d]*\)|[\[\]()\"'“”‘’:=~-]", " ", text)
    return re.sub(r"[·&+/]", " 및 ", text).split()


def _bare(word: str) -> str:
    return re.sub(r"(?<=.)[은는이가을를의]$", "", word)


def _head(gap: str) -> list[str]:
    words = _words_of(gap)
    for index in range(len(words) - 1, -1, -1):
        if _PER.search(words[index]):
            words = words[index + 1:]
            break
    while words and (words[-1] in _FILLERS or _bare(words[-1]) in _FILLERS):
        words.pop()
    while words and words[0] in _FILLERS:
        words.pop(0)
    if words:
        words[-1] = _bare(words[-1])
    return words


def _object_phrase(words: Sequence[str]) -> str:
    """수치 뒤에 오는 대상. 조사가 붙은 낱말에서 끝난다."""
    phrase = ""
    for word in words:
        word = re.sub(r"(?:입니다|이에요|예요)$", "", word)
        if not word or word in _NEUTRAL or _bare(word) in _NEUTRAL:
            continue
        phrase += _bare(word)
        if _bare(word) != word:
            break
    return phrase


def extract_amounts(text: str) -> list[tuple]:
    """수치마다 ((값, 단위, 범위), 앞 대상 낱말, 뒤 낱말, 뒤 낱말이 "담은"·"의"로 이어지는 방식, 앞 포장 수량의 대상을 이어받았는가). 단위가 없으면 빈 문자열."""
    amounts = []
    for segment in _SEGMENT.split(_normalize(text)):
        names = [m.span() for m in _NAME_NUMBER.finditer(segment)]
        found = [m for m in QUANTITY_RE.finditer(segment) if not any(a <= m.start() < b for a, b in names)]
        end, counted = 0, []
        for index, match in enumerate(found):
            number, scale, unit = match.groups()
            value = Decimal(number.replace(",", "")) * _SCALE.get(scale, 1)
            unit = (unit or "").lower()
            unit = _UNIT_NAMES.get(unit, unit)
            for kind, table in (("mass", _MASS), ("volume", _VOLUME)):
                if unit in table:
                    value, unit = value * table[unit], kind
                    break
            gap = segment[end:match.start()]
            if index:
                gap = gap[_ATTACHED.match(gap).end():]
            head = _head(gap)
            packed = not head and bool(counted)  # "비타민 D 1포당 10mg": 앞 포장 수량의 대상을 이어받는다
            head = head or counted
            after = segment[match.end():found[index + 1].start() if index + 1 < len(found) else len(segment)]
            bound = _BOUND_AFTER.match(after)
            if bound and unit in _COUNT_UNITS and bound[1] in ("부터", "까지"):
                bound = None  # "1포부터 시작"은 범위 주장이 아니다
            if bound:
                after = after[bound.end():]
            else:
                bound = _BOUND_BEFORE.search(segment[end:match.start()])
            link = _LINK.match(after)
            how = "of" if link["of"] else "verb" if link["verb"] else "object" if link["object"] else ""
            amounts.append(((value, unit, _BOUNDS[bound[1]] if bound else ""), head, [] if how == "object" else _words_of(after[link.end():]), how, packed))
            counted = head if unit in _COUNT_UNITS else []
            end = match.end()
    return amounts


def _names_product(head: Sequence[str], title: str, ingredients: set[str], short: str = "") -> bool:
    """수치 앞말이 제품 자체를 가리키는가. 꾸밈말이 붙은 제품명("간편하게 즐기는 여주즙")까지 본다.

    제품명이 원료명과 같으면 원료 함량으로도 읽히므로 꾸밈말은 인정하지 않는다. "비타민C와 여주즙"처럼 이어진 것도 뺀다.
    short: 줄여 쓴 제품명("구운 아몬드"의 "아몬드"). 원료 함량("1봉에 아몬드 25g")과 섞이지 않게 포장 수량 바로 뒤 용량에만 준다.
    """
    if "".join(head) in ("", title, short):
        return True
    return bool(title) and title not in ingredients and any(
        "".join(head[i:]) == title and not _CONJUNCTION.search(head[i - 1]) and _MODIFIER.search(head[i - 1])
        for i in range(1, len(head)))


def _same_target(amount: tuple, evidence: Sequence[tuple], title: str, products: set[str],
                 ingredients: set[str] = frozenset(), short: str = "") -> bool:
    """값·단위가 같은 근거 가운데 적용 대상까지 같은 것이 있는가."""
    quantity, head, after, how, packed = amount
    same = [e for e in evidence if e[0] == quantity]
    if quantity[1] in _COUNT_UNITS:
        return bool(same)
    for _, known_head, known_after, *_ in same:
        target = "".join(known_head) or _object_phrase(known_after)
        if target == title:
            target = ""
        if not target:  # 대상 없이 적은 근거("1병에 10mg")는 다른 대상에 붙이지 않는다
            phrase = _object_phrase(after)
            if _names_product(head, title, ingredients, short if packed else "") and (phrase in ("", title) or (how == "verb" and phrase in products)):
                return True
        elif head:
            if any("".join(head[i:]) == target and not (i and _CONJUNCTION.search(head[i - 1]))
                   for i in range(len(head))):
                return True
        elif any("".join(map(_bare, after[:n])) == target for n in range(1, len(after) + 1)):
            return True
    return False


def approved_phrases(fact_text: str) -> dict[str, bool]:
    """인정 문구의 효능 표현(띄어쓰기·조사 제외) → 인정 문구가 "수 있"으로 말하는지.

    효능·질병 낱말이 없는 조각은 쓰지 않는다.
    """
    phrases: dict[str, bool] = {}
    for piece in _CLAIM_PIECES.split(_normalize(fact_text)):
        if "도움" not in piece:
            continue
        core = _CLAIM_TAIL.sub("", piece.split("도움")[0]).strip()
        core = re.sub(r"^.*?섭취(?:는|가|은)\s*|^(?:인체|우리\s*몸)의?\s*", "", core)
        possible = bool(re.search(r"수(?:도)?\s*있", piece[piece.index("도움"):]))
        variants = {core}
        if "하여" in core:  # "위점막을 보호하여 위건강"의 "위건강"
            variants.add(core.split("하여")[-1].strip())
        if both := re.match(r"(.+?)\s*(?:및|·)\s*(.+?)\s*(건강)$", core):  # "관절 및 연골 건강"
            variants |= {f"{both[1]} {both[3]}", f"{both[2]} {both[3]}"}
        for variant in variants:
            squashed = re.sub(r"[\s을를의에]", "", variant)
            if len(squashed) >= 3 and (FUNCTION_RE.search(squashed) or DISEASE_RE.search(squashed)):
                phrases[squashed] = phrases.get(squashed, True) and possible
    return phrases


def _without_approved(text: str, phrases: dict[str, bool]) -> str:
    """인정 표현 바로 뒤에 인정 문구만큼 완화한 말(또는 목적 표현)이 오면 지운다. 남은 효능 낱말은 확인되지 않은 것이다.

    확인된 표현끼리 "및"·"와"·쉼표로 이어지면 뒤의 완화 말을 함께 쓴다. 확인되지 않은 말이 끼면 이어지지 않는다.
    """
    if not phrases:
        return text
    ordered = sorted(phrases, key=len, reverse=True)
    loose = [_LOOSE.join(map(re.escape, phrase)) for phrase in ordered]
    single = re.compile("|".join(f"({p})" for p in loose))
    one = f"(?:{'|'.join(loose)})"
    chain = re.compile(f"{one}(?:{_JOINER}{one})*")

    def drop(match: re.Match) -> str:
        possible = any(phrases[ordered[m.lastindex - 1]] for m in single.finditer(match.group()))
        hedge = f"{_CAN_HELP if possible else _HELPS}|{_PURPOSE}"
        return " " if re.match(hedge, match.string[match.end():]) else match.group()

    # 같은 문장에서 단정하면 완화 표현이 있어도 인정하지 않는다
    return "".join(s if _ASSERTIVE.search(s) else chain.sub(drop, s) for s in _sentences(text))


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[가-힣A-Za-z]{2,}", text) if w != "원산지"}


def _origin_claims(text: str) -> list[tuple[str, str, str]]:
    """(원산지, 대상 낱말, 그 문장)."""
    return [("국산" if origin in ("국내산", "한국산") else origin, target, sentence)
            for sentence in _sentences(text) for origin, target in ORIGIN_RE.findall(sentence)]


def _new_origin(text: str, evidence: Sequence[str], ingredients: Sequence[str]) -> bool:
    """제품 정보에 없는 원산지이거나, 그 원산지를 다른 대상(국산 보리 → 국산 원료)에 붙였으면 True."""
    for origin, target, sentence in _origin_claims(text):
        words, stated = set(), False
        for value in evidence:
            if any(origin == found for found, _, _ in _origin_claims(value)):
                stated = True
                words |= _words(ORIGIN_RE.sub(r" \2 ", value)) or {w for i in ingredients for w in _words(i)}
        if not stated:
            return True
        if not target or target.startswith(("입", "이", "인", "임")):  # "보리는 국산입니다"
            if not any(word in sentence for word in words):
                return True
        elif not any(target.startswith(word) or word.startswith(target) for word in words):
            return True
    return False


def check_suggestion(text: str, *, product_info: Iterable[str | None] = (), names: Iterable[str | None] = (),
                     confirmed_facts: Iterable[dict] = (), health_functional: bool = False) -> tuple[str, ...]:
    """걸린 규칙 이름 (위 docstring 순서). 빈 튜플이면 통과.

    names: 제품명(첫 번째)·주원료. 그 이름 안의 효능 낱말은 주장으로 보지 않는다.
    confirmed_facts: 판정 경로가 CONFIRMED로 확인한 제품 사실 {factText, conditions}.
    """
    text = _normalize(text)
    info = [_normalize(v) for v in product_info if v]
    names = [_normalize(n).strip() for n in names if n]
    facts = list(confirmed_facts)
    # 부정한 절("10g 아님", "무첨가는 아닙니다")은 근거에서 뺀다
    clauses = [c for v in info for c in re.split(r"[!?\n]|(?<!\d)[.,]|[.,](?!\d)", v) if not _NEGATION.search(c)]
    official = [_normalize(" ".join([f.get("factText") or "", *(f.get("conditions") or [])])) for f in facts]
    approved: dict[str, bool] = {}
    for fact in facts:
        for phrase, possible in approved_phrases(fact.get("factText") or "").items():
            approved[phrase] = approved.get(phrase, True) and possible
    unclaimed = _without_approved(text, approved)

    credential = _HFF_LABEL.sub(" ", unclaimed) if health_functional else unclaimed
    if facts:
        credential = _RECOGNIZED_INGREDIENT.sub(" ", credential)
    effects = unclaimed
    for name in sorted(names, key=len, reverse=True):
        if len(name) >= 2 and not FUNCTION_RE.fullmatch(name):
            effects = effects.replace(name, " ")

    known_amounts = [a for value in [*clauses, *official] for a in extract_amounts(value)]
    products = {"".join(_words_of(n)) for n in names}
    title = "".join(_words_of(names[0])) if names else ""
    ingredients = {"".join(_words_of(n)) for n in names[1:]}
    last = _words_of(names[0])[-1:] if names else []
    short = "".join(last) if set(last) == ingredients else ""  # 제품명의 끝말이면서 하나뿐인 주원료일 때만
    known_facts = {_squash(m.group()) for value in clauses for m in FACT_RE.finditer(value)}
    # 확인된 인정번호를 그대로 적은 "제2025-9호"는 수치가 아니다. 다른 번호는 그대로 수치로 남는다
    figures = re.sub(r"365\s*일", " ", text)
    for no in {no for v in official for no in re.findall(r"인정번호\s*제?\s*(\d{4}-\d+)", v)}:
        figures = re.sub(rf"제\s*{no}\s*호", " ", figures)
    checks = (
        ("DISEASE", DISEASE_RE.search(unclaimed)),
        ("ABSOLUTE", ABSOLUTE_RE.search(text)),
        ("UNVERIFIED", CREDENTIAL_RE.search(credential)),
        ("NEW_FUNCTION", FUNCTION_RE.search(effects) or EFFECT_RE.search(effects)),
        ("NEW_PROOF", PROOF_RE.search(text)),
        ("NEW_NUMBER", any(not _same_target(a, known_amounts, title, products, ingredients, short)
                           for a in extract_amounts(figures))),
        ("NEW_FACT", {_squash(m.group()) for m in FACT_RE.finditer(text)} - known_facts
         or _new_origin(text, clauses, names)),
    )
    return tuple(name for name, hit in checks if hit)
