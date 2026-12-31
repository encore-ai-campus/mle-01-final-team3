"""일반식품 광고가 영양성분의 기능을 말하면서 함량을 적지 않았는지 규칙으로 찾는다 (모델 호출 없음).

기준(2026-12-30 팀 합의): 정해진 기능 문구와 함량을 광고에 함께 적으면 별표 1 제3호 단서 가목의 예외, 함량이 없으면 제3호.
판정 모델이 이 차이를 놓쳐서(재학습 모델은 학습한 문구도 0/8) review_checks가 "법무 검토 필요" 표시를 붙일 때 쓴다.

- "칼슘은 뼈와 치아 형성에 필요해요"처럼 '기능 낱말 + 필요/도움'이 있을 때만 본다. "비타민D를 넣은 요구르트"는 기능 문구가 아니다.
- 함량은 단위가 붙은 숫자(5μg, 300mg)이고, 바로 앞에 나온 영양성분의 것으로 본다. 앞에 없으면 바로 뒤의 것이다.
- "1일 기준치의 30%"만 적은 경우는 함량으로 인정할지 정한 기준이 없어서 함량이 없는 것으로 보고 표시한다.
"""
import re
import unicodedata

_NUTRIENT = re.compile(
    r"비타민\s*(?:B\s*\d{1,2}|[A-K])?|베타카로틴|나이아신|판토텐산|엽산|비오틴|칼슘|마그네슘|칼륨|아연|셀렌|셀레늄|요오드|망간"
    r"|몰리브덴|크롬|식이섬유|단백질|(?<![가-힣])구리|(?<![가-힣])철(?=분|은|이|을|\s|\d)", re.I)
# 기능 낱말 뒤 가까이에 '필요·도움'이 오는 곳. "하루에 필요한 비타민"처럼 기능 낱말이 없으면 잡지 않는다
_FUNCTION = re.compile(r"(?:형성|생성|합성|유지|보호|대사|흡수|이용|기능|활성|작용|응고|적응|분열|발달|운반)"
                       r"[^.!?\n]{0,10}?(?:필요|도움|돕|도와)")
_AMOUNT = re.compile(r"\d[\d,.]*\s*(?:mg|μg|ug|mcg|g|IU|밀리그램|마이크로그램)(?![a-z])", re.I)
_MODIFIED = re.compile(r"(?:필요한|(?:도움을\s*)?주는|도움이?\s*되는|돕는)\s*$")
_REACH = 40  # 영양성분 이름과 기능 낱말 사이의 최대 글자 수


def _name(text: str) -> str:
    return re.sub(r"\s+", "", text).upper()


def nutrient_without_amount(ad_text: str) -> str | None:
    """기능을 말했지만 함량이 없는 첫 영양성분 이름. 없으면 None."""
    text = unicodedata.normalize("NFKC", ad_text or "")  # ㎎→mg, ㎍→μg, B₁→B1
    nutrients = [(m.start(), m.end(), _name(m.group())) for m in _NUTRIENT.finditer(text)]
    with_amount = set()
    for amount in _AMOUNT.finditer(text):
        before = [name for _, end, name in nutrients if end <= amount.start()]
        after = [name for start, _, name in nutrients if start >= amount.end()]
        if before or after:
            with_amount.add(before[-1] if before else after[0])
    for function in _FUNCTION.finditer(text):
        # "뼈 형성에 필요한 칼슘"은 바로 뒤의 영양성분, "칼슘은 뼈 형성에 필요"는 같은 문장에서 먼저 나온 영양성분을 말한다
        name = next((n for start, _, n in nutrients
                     if start >= function.end() and _MODIFIED.search(text[function.start():start])), None)
        if name is None:
            sentence = max(text.rfind(mark, 0, function.start()) for mark in "!?\n")
            sentence = max(sentence, text.rfind(". ", 0, function.start()))
            name = next((n for start, end, n in nutrients
                         if start > sentence and end <= function.start() <= end + _REACH), None)
        if name and name not in with_amount:
            return name
    return None
