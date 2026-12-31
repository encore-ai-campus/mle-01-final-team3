"""보존료를 쓸 수 없는 식품이 "무보존료"를 내세웠는지 규칙으로 찾는다 (모델 호출 없음).

근거: 「식품등의 부당한 표시 또는 광고의 내용 기준」 제2조제3호나목. 그 식품에 쓰지 못하도록 정한 보존료가 없다는 표시·광고는
부당하고, 예시로 면류·김치·만두피·양념육류·포장육의 "보존료 무첨가", "무보존료"를 든다.
판정 모델은 이 조항을 거꾸로 읽거나(epoch2) 식품이 아니라 함께 받은 근거를 따라 답해서(재학습 모델)
review_checks가 "법무 검토 필요" 표시를 붙일 때 쓴다.

- 고시가 예로 든 다섯 종류만 본다. 치즈·된장·음료처럼 목록에 없는 식품은 표시하지 않는다.
- 식품은 광고 문구에서 먼저 찾고, 없으면 심의 제목에서 찾는다.
- 김치찌개·김치만두, 불고기버거, 파스타 소스처럼 이름만 들어간 다른 식품은 뺀다.

"방부제"는 따로 본다(preservative_term). 같은 고시 제2조제3호사목은 「식품첨가물의 기준 및 규격」에 없는 명칭을 쓴 표시·광고를
부당하다고 하고 "무방부제", "방부제 무첨가"를 예로 든다. 명칭을 쓴 것 자체가 문제라서 식품 종류나 "없다"는 표현은 따지지 않는다.
"""
import re
import unicodedata

_WORD = r"(?:보존료|방부제)"
_CLAIM = re.compile(
    rf"(?:무|無)\s*(?:\(無\)\s*)?(?:합성\s*)?{_WORD}"
    rf"|{_WORD}[^.!?\n]{{0,15}}?(?:무\s*첨가|無\s*첨가|없|않|안\s*(?:넣|쓴|써|들어)|제로|zero|free|프리|(?<!\d)0\s*%|뺐|뺀)", re.I)
_TERM = re.compile(r"방\s*부\s*제(?!\s*거)")  # "방부 제거"는 뺀다
_MEAT_CUT = r"(?:등심|안심|삼겹살|목살|앞다리살|뒷다리살|채끝|갈비살|차돌박이|항정살)"
_NOT_RAW = r"(?!\s*(?:햄|소시지|베이컨|육포|돈까스|돈가스|까스|카츠|커틀릿|맛))"
_FOODS = (
    ("만두피", re.compile(r"만두피")),
    ("김치", re.compile(r"김치(?!\s*(?:찌개|볶음밥|전(?![가-힣])|만두|국|라면|우동|맛|양념|냉장고))|깍두기|겉절이|동치미")),
    ("면류", re.compile(
        r"면류|면\s*사리|면발|보존료\s*면(?![가-힣])|생면(?!부지)|건면|냉면|쫄면|당면(?!한|하|\s*과제)|(?<![가-힣])[소중]면"
        r"|국수|(?:컵|봉지|생|비빔|짜장)라면|(?<![가-힣])라면(?!\s*스프)|(?:우동|파스타|스파게티)(?!\s*(?:소스|국물))")),
    ("양념육류", re.compile(
        r"양념육|불고기(?!\s*(?:버거|피자|맛|소스|양념|김밥))|제육|주물럭|닭갈비(?!\s*(?:맛|소스|양념))"
        rf"|(?:양념|LA)\s*(?:소|돼지|닭|한우|한돈)?\s*갈비(?!\s*(?:맛|소스|탕))|양념\s*(?:한\s*)?{_MEAT_CUT}{_NOT_RAW}")),
    ("포장육", re.compile(rf"포장육|{_MEAT_CUT}{_NOT_RAW}")),
)


def preservative_term(ad_text: str) -> bool:
    """광고가 식품첨가물 공전에 없는 명칭인 "방부제"를 썼는지."""
    return bool(_TERM.search(unicodedata.normalize("NFKC", ad_text or "")))


def banned_preservative_claim(ad_text: str, title: str = "") -> str | None:
    """보존료가 없다고 내세운, 보존료를 쓸 수 없는 식품의 종류. 해당하지 않으면 None."""
    text = unicodedata.normalize("NFKC", ad_text or "")
    if not _CLAIM.search(text):
        return None
    for source in (text, unicodedata.normalize("NFKC", title or "")):
        for name, pattern in _FOODS:
            if pattern.search(source):
                return name
    return None
