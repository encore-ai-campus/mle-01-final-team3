"""Agent가 '확인하지 않아도 되는 말'이라고 보낸 자리를 백엔드가 다시 읽는다. 형태소 분석기도 모델도 쓰지 않는다.

Agent의 이유(reason)와 판정 이름은 근거로 쓰지 않는다. 화면에 보여 줄 설명일 뿐이다.
- 근거가 붙은 절: 근거가 덮지 못한 말이 모두 아래 짧은 목록으로 설명돼야 한다. 모르는 말이 하나라도 있으면 보류한다.
- 주장이 아니라고 한 절: 수치, 외국어, 재거나 확인할 수 있는 성질을 부르는 말이 있으면 보류한다.
  여기 없는 말로 적은 주장까지 찾아내지는 못한다. 그 판단은 Agent의 몫으로 남는다.
보류는 허위라는 뜻이 아니다.
"""
import re

_SENSE = r"(?:향긋|은은|달콤|고소|구수|상큼|새콤|달달|담백|따뜻|따끈|포근|느긋|소중|쌉싸름)한|부드러운|향기로운|여유로운|고마운"
_DOING = r"(?:만나|즐기|드시|마시|나누|함께하|전하|선물하|맛보|느끼|누리|건네|챙기|여)는"
_ADNOMINAL = rf"(?:{_SENSE}|{_DOING}|\S*(?:선물|마시|즐기|나누|챙기)(?:하기|기) 좋은)"
_CASE = r"(?:을|를|이|가|은|는|의|과|와|도|에|로|으로)?"
_NOUN = r"(?:하루|아침|점심|오후|오전|저녁|주말|휴일|일상|순간|오늘|여유|휴식|기분|마음|향|향기|풍미|맛|친구|가족|이웃|선물|퇴근길|출근길|한 (?:잔|모금|입|숟갈))"
_ASK = r"(?:만나|즐겨|나눠|전해|선물해|느껴|누려|챙겨|마셔|맛)?\s?보세요|(?:만나|즐기|나누|전하|선물하|느끼|누리|챙기|건네|드)세요|즐겨요|만나요|나눠요|함께해요|함께하세요"
_WORD = re.compile(rf"(?:{_ADNOMINAL}|{_ASK}|{_NOUN}{_CASE}|□{_CASE}|(?:드시|마시|먹으)면)(?=\s|$)")
# 근거 바로 앞에 와도 그 뜻을 넓히지 않는 말. "임산부의", "단숨에", "아침에"는 아니다
_BEFORE = re.compile(rf"(?:^|\s)(?:{_ADNOMINAL}|□(?:은|는|이|가|의)?|(?:드시|마시|먹으)면)$")
_AFTER = re.compile(r"(?:(?:을|를)?\s?줄\s?수\s?있)?(?:음|습니다|어요|는|다|고|으며|을|를|은|이|가|의|과|와|으로|로|입니다|이에요|예요)?(?=\W|$)")
_CHECKABLE = re.compile(r"""(?:^|\s)(?:안전|무해|건강|신선|싱싱|깨끗|청결|순수|완벽|충분|풍부|유일|우수|탁월|확실|정확|투명|엄격|저렴|최고|최초|최대|제일|가장|훨씬|절대|전혀|언제나|무조건|반드시|즉시
 |면역|혈행|혈압|혈당|혈관|관절|피로|소화|갈증|기침|감기|변비|붓기|체중|수면|당뇨|염증|통증|숙취|기억력|집중력|체력|기력|활력|효과|효능|영양|질병|증상|체질|다이어트|부작용|치료|예방|개선|도움
 |함유|함량|용량|중량|원산지|국산|국내산|수입산|유기농|무농약|무첨가|첨가|원료|제조|보관|냉장|냉동|상온|인증|특허|검사|임상|의사|약사|전문가|병원|식약처)""", re.X)


def names_of(title: str | None, ingredients: list[str] | None, category: str | None = None) -> list[str]:
    """이 심의 건에 적힌 제품명(전체와 끝 낱말)과 원료명. 건강기능식품으로 접수한 건은 그 분류 이름도 넣는다. 긴 것부터."""
    words = (title or "").split()
    found = {title or "", *(words[-1:] if words and not re.search(r"[0-9A-Za-z]", words[-1]) else ()), *(ingredients or ()),
             *(("건강기능식품",) if category == "HEALTH_FUNCTIONAL_FOOD" else ())}
    return sorted((n for n in found if n.strip()), key=len, reverse=True)


def _named(text: str, names: list[str]) -> str:
    """제품명과 원료명을 표시 하나로 바꾼다. 다른 낱말의 일부("홍삼"과 "홍삼정과")는 건드리지 않는다."""
    for name in names:
        text = re.sub(rf"(?<!\w){re.escape(name)}(?={_CASE}(?:\W|$))", "□", text)
    return " ".join(re.sub(r"[^\w\s□■%]", " ", text).split())


def explained(text: str, a: int, b: int, proved: set[int], daily: bool, total: bool, names: list[str]) -> bool:
    """근거가 붙은 절에서 근거 밖의 말이 모두 설명되고, 근거의 뜻을 넓히지 않는가."""
    cells = "".join("■" if i in proved else text[i] if text[i] != "■" else "?" for i in range(a, b))
    parts = re.split(r"■(?:\s*■)*", cells)
    for i, part in enumerate(parts):
        rest = part
        if i:                                                       # 근거에 붙은 조사와 끝말
            ending = _AFTER.match(rest)
            if not ending and rest[:1].isalnum():
                return False
            rest = rest[ending.end():] if ending else rest
        rest = _named(rest, names)
        if i < len(parts) - 1:                                      # 다음 근거 바로 앞
            if part[-1:].isalnum() and rest and not (daily or total):   # 낱말 가운데서 끊긴 근거
                return False
            if daily:
                rest = re.sub(r"(?:^|\s)(?:하루|일일)$", "", rest)
            if total:
                rest = re.sub(r"(?:^|\s)(?:총|전체)?\s?(?:내용량|중량|용량)?$", "", rest)
            if rest and not _BEFORE.search(rest):
                return False
        at = 0
        while at < len(rest):
            m = _WORD.match(rest, at)
            if not m:
                return False
            at = m.end() + 1
    return True


def looks_checkable(text: str, names: list[str]) -> bool:
    """주장이 아니라고 한 절에 따로 확인해야 할 말이 보이는가."""
    said = _named(text, names)
    return bool(re.search(r"[0-9A-Za-z%]", said) or _CHECKABLE.search(said))
