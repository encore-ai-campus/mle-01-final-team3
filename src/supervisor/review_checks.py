"""판정 일관성 점검 (자기성찰 대안, 규칙 · 모델 호출 없음).

팀 합의 (2026-12-15)
- OpenAI로 판정을 다시 내리지 않는다. 법무팀 검토와 겹치고, 결과가 엇갈리면 일만 늘어난다.
- 대신 "판정과 근거가 서로 맞는지"만 규칙으로 확인한다. 판정은 바꾸지 않고 "법무 검토 필요" 표시만 만든다.
- 표시는 완료 통지의 report.legalCheckFlags로 백엔드에 보내고, 워커 로그와 체크포인터(review_flags)에도 남긴다 (2026-12-17).
- 표시가 너무 자주 붙으면 경보가 아니라 소음이 된다. 표시 비율이 FLAG_RATE_LIMIT(20%)를 넘으면 규칙을 다시 본다
  (scripts/review_flag_rate.py).

점검 규칙 (CHECKS_VERSION)
1. CODE_NOT_IN_CITED_LAW: 인용한 법령 중 판정 위반 코드를 허용하지 않는 조항이 있다
   (기존 검증은 "하나라도 허용하면 통과"라서, 다른 호의 조항을 섞어 인용한 경우를 여기서 잡는다)
2. QUOTE_NOT_IN_AD: 판정 이유가 따옴표로 짚은 표현이 광고 문구에 없다
   (법령·사례 원문을 인용한 것은 뺀다. 띄어쓰기나 "ㆍ"/"또는" 같은 작은 차이는 같은 표현으로 본다.
    위반 코드('1-나')·근거 번호('law:…')·영문 낱말('fact')을 따옴표로 쓴 것도 광고 표현이 아니므로 뺀다 — checks-v2)
3. LAW_NOT_IN_FORCE: 인용한 법령의 시행일이 심의 기준일보다 뒤다
4. UNSUITABLE_WITHOUT_LAW: 부적합 판정인데 인용한 법령 근거가 0건이다
   (지금은 기존 검증이 이 경우를 INVALID_MODEL_OUTPUT으로 실패시켜서 나오지 않는다. 검증이 바뀌어도 놓치지 않게 둔다)
5. LAW_VALIDITY_UNKNOWN: 판정이 시행 상태 미확인 법령을 인용했다 (판정 검증에서 표시).

추가 규칙 (AGENT_REVIEW_EXTRA_CHECKS=on일 때만, 기본 off)
6. RATIONALE_AGAINST_DECISION: 적합 판정인데 판정 이유는 금지 조항에 "해당한다"고 적었다 (단서·제외를 말하면 뺀다)
7. RATIONALE_CODE_MISMATCH: 부적합 판정 이유에 적은 별표 1의 호가 판정 위반 코드의 호와 다르다
8. FACT_NOT_PROVIDED: 받은 제품 정보가 없는데 "실제 내용량", "실제 소비기한"처럼 제품 사실을 확인한 것처럼 적었다
12. CLAUSE_NOT_FOR_PRODUCT: 조문이 정한 품목과 심의 제품의 품목이 다르다. 건강기능식품이 아닌 제품에 4-나·5-아
    ("건강기능식품의 경우"), 건강기능식품에 제3호("건강기능식품이 아닌 것을")를 적용했거나, 적합 이유로 그 품목에는
    적용되지 않는 단서(일반식품의 별표 1 제1호 단서, 건강기능식품의 제3호 단서)를 들었다

영양성분 규칙 (AGENT_REVIEW_NUTRIENT_CHECK=on일 때만, 기본 off)
9. NUTRIENT_AMOUNT_MISSING: 건강기능식품이 아닌 제품을 적합으로 판정했는데, 광고가 영양성분의 기능을 말하면서 함량을 적지 않았다
   (별표 1 제3호 단서 가목은 기능과 함량을 함께 나타낼 때의 예외다. 찾는 규칙은 nutrient_amount.py)

보존료 규칙 (AGENT_REVIEW_PRESERVATIVE_CHECK, 기본 on — 2026-12-31 운영 결정. 끄려면 off)
10. PRESERVATIVE_CLAIM_ON_BANNED_FOOD: 적합으로 판정했는데, 보존료를 쓸 수 없는 식품(면류·김치·만두피·양념육류·포장육)이
    보존료가 없다고 내세웠다 (부당 표시 고시 제2조제3호나목. 찾는 규칙은 preservative_claim.py)
11. PRESERVATIVE_TERM: 적합으로 판정했는데, 광고가 "방부제"라는 말을 썼다 ("무방부제", "방부제 무첨가" 등.
    부당 표시 고시 제2조제3호사목: 「식품첨가물의 기준 및 규격」에 없는 명칭을 쓴 표시·광고. 식품 종류와 관계없다 — checks-v6)

표시 한 건: {"rule": 규칙 이름, "message": 법무팀이 읽을 문장, "evidenceIds": 관련 근거}
"""
import os
import re
from difflib import SequenceMatcher

from .nutrient_amount import nutrient_without_amount
from .preservative_claim import banned_preservative_claim, preservative_term
from .review_jobs import ReviewJob
from .suggestion_info import skipped_info

CHECKS_VERSION = "checks-v6"
FLAG_RATE_LIMIT = 0.2
LAW_VALIDITY_UNKNOWN = "LAW_VALIDITY_UNKNOWN"
NUTRIENT_AMOUNT_MISSING = "NUTRIENT_AMOUNT_MISSING"
PRESERVATIVE_CLAIM = "PRESERVATIVE_CLAIM_ON_BANNED_FOOD"
PRESERVATIVE_TERM = "PRESERVATIVE_TERM"
CLAUSE_NOT_FOR_PRODUCT = "CLAUSE_NOT_FOR_PRODUCT"
EXTRA_RULES = ("RATIONALE_AGAINST_DECISION", "RATIONALE_CODE_MISMATCH", "FACT_NOT_PROVIDED", CLAUSE_NOT_FOR_PRODUCT)
_HFF = "HEALTH_FUNCTIONAL_FOOD"
_NOT_HFF = ("GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD")
_HFF_ONLY_CODES = ("4-나", "5-아")  # 조문이 "건강기능식품의 경우", "해당 건강기능식품의"로 품목을 정한 목
RULES = ("CODE_NOT_IN_CITED_LAW", "QUOTE_NOT_IN_AD", "LAW_NOT_IN_FORCE", "UNSUITABLE_WITHOUT_LAW",
         LAW_VALIDITY_UNKNOWN, *EXTRA_RULES, NUTRIENT_AMOUNT_MISSING, PRESERVATIVE_CLAIM, PRESERVATIVE_TERM)

# 한 글자 인용('3')도 짝을 맞춰 읽어야 한다. 건너뛰면 그 닫는 따옴표와 다음 여는 따옴표 사이("에 해당하며")를 인용으로 읽는다
_QUOTED = re.compile(r"[\"“”'‘’「『]([^\"“”'‘’「」『』]{1,80})[\"“”'‘’」』]")
# 광고 표현이 아닌 따옴표: 위반 코드(1-나, 8, 5-아), 근거 번호(law:…, case:…, fact:…), 영문·숫자만 있는 낱말(fact, R030)
# (중국어 같은 다른 글자는 빼지 않는다. 모델이 엉뚱한 문장을 인용한 경우라 잡아야 한다)
_NOT_AD_TEXT = re.compile(r"\d{1,2}(-[가-힣])?|[a-z]+:\S+|[\x00-\x7f]+")


def _is_ad_quote(quote: str) -> bool:
    return not _NOT_AD_TEXT.fullmatch(quote.strip())


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _appears(quote: str, text: str, threshold: float = 0.8) -> bool:
    """quote가 text에 (거의) 그대로 있는지. 띄어쓰기는 무시하고, "예방ㆍ치료"/"예방 또는 치료"처럼 조금 바꿔 쓴 것도 인정한다.

    quote 글자 중 text와 두 글자 이상 이어서 맞는 부분이 threshold 이상이면 있다고 본다 (8글자 이상일 때만).
    """
    quote, text = _compact(quote), _compact(text)
    if not quote or quote in text:
        return True
    if len(quote) < 8:  # 짧은 표현은 글자 조각이 우연히 맞기 쉬워서 그대로 있을 때만 인정한다
        return False
    blocks = SequenceMatcher(None, quote, text, autojunk=False).get_matching_blocks()
    return sum(block.size for block in blocks if block.size >= 2) / len(quote) >= threshold


def _flag(rule: str, message: str, evidence_ids: list[str] | None = None) -> dict:
    return {"rule": rule, "message": message, "evidenceIds": evidence_ids or []}

# "제2조 제3호나목"처럼 조가 앞에 붙은 것은 고시·법 조항이다. 별표 1의 호가 아니므로 코드 비교에서 뺀다
_CLAUSE = re.compile(r"(제\s*\d+\s*조(?:\s*제\s*\d+\s*항)?\s*)?제\s*(\d{1,2})\s*호(?:\s*[가-힣]\s*목)?")
_AFFIRMED = re.compile(r"제\s*\d{1,2}\s*호(?:\s*[가-힣]\s*목)?에\s*해당(?:한다|합니다|하므로|해)")
_EXCEPTION = re.compile(r"단서|제외")
_NOT_APPLICABLE = re.compile(r"해당하지\s*않|해당되지\s*않|단서|제외")
_FACT_CLAIM = re.compile(r"실제\s*(?:제품의?\s*)?(?:내용량|용량|중량|함량|원재료|원료|원산지|소비기한|유통기한|제조일|산란일)")


def _extra_checks_on() -> bool:
    return os.environ.get("AGENT_REVIEW_EXTRA_CHECKS", "off").strip().lower() == "on"


def _nutrient_check_on() -> bool:
    return os.environ.get("AGENT_REVIEW_NUTRIENT_CHECK", "off").strip().lower() == "on"


def _preservative_check_on() -> bool:
    """설정하지 않으면 켠다(2026-12-31 운영 결정). off면 끈다."""
    return (os.environ.get("AGENT_REVIEW_PRESERVATIVE_CHECK") or "on").strip().lower() not in {"off", "0", "false", "no"}


def _extra_flags(finding: dict, product_facts: list[str]) -> list[dict]:
    """판정 이유가 판정·위반 코드·받은 제품 정보와 맞는지 본다. 광고 문구를 옮긴 앞부분(「…」:)은 보지 않는다."""
    rationale = (finding.get("rationale") or "").split("」:", 1)[-1]
    flags = []
    if finding.get("decision") == "SUITABLE":
        if _AFFIRMED.search(rationale) and not _EXCEPTION.search(rationale):
            flags.append(_flag("RATIONALE_AGAINST_DECISION", "적합 판정인데 판정 이유는 금지 조항에 해당한다고 적었습니다."))
    elif code := finding.get("violationCode"):
        sentences = [s for s in re.split(r"(?<=\.)\s+", rationale) if not _NOT_APPLICABLE.search(s)]
        written = {number for s in sentences for article, number in _CLAUSE.findall(s) if not article}
        if written and code.split("-")[0] not in written:
            flags.append(_flag("RATIONALE_CODE_MISMATCH", f"판정 이유에 적은 조항이 판정 위반 유형 {code}와 다릅니다."))
    if not product_facts and _FACT_CLAIM.search(rationale):
        flags.append(_flag("FACT_NOT_PROVIDED", "제품 정보를 받지 않았는데 판정 이유가 실제 제품 정보를 확인한 것처럼 적었습니다."))
    return flags

def _clause_not_for_product(finding: dict, category: str | None) -> dict | None:
    """조문이 정한 품목과 심의 제품의 품목이 맞는지 본다. 품목을 모르면 보지 않는다."""
    code = finding.get("violationCode")
    if finding.get("decision") == "UNSUITABLE":
        if (category in _NOT_HFF and code in _HFF_ONLY_CODES) or (category == _HFF and code == "3"):
            target = "건강기능식품이 아닌 제품" if category == _HFF else "건강기능식품"
            return _flag(CLAUSE_NOT_FOR_PRODUCT, f"판정 위반 유형 {code}는 {target}에 적용하는 조항인데 심의 제품의 품목과 다릅니다.")
        return None
    clause = {_HFF: "3"}.get(category) or ("1" if category in _NOT_HFF else None)
    rationale = (finding.get("rationale") or "").split("」:", 1)[-1]
    if clause and any(re.search(rf"제\s*{clause}\s*호\s*(?:의\s*)?단서", s) and not re.search(r"않|아니|없", s)
                      for s in re.split(r"(?<=\.)\s+", rationale)):
        return _flag(CLAUSE_NOT_FOR_PRODUCT, f"적합 이유로 든 별표 1 제{clause}호 단서는 심의 제품의 품목에 적용되지 않습니다.")
    return None


def check_report(completion: dict, evidence: dict, ad_text: str, as_of: str) -> list[dict]:
    """성공한 판정의 완료 통지(completion)를 판정 입력(evidence, FixedSearchResult camelCase JSON)과 맞춰 본다.

    실패한 심의나 보고서가 없는 통지는 점검하지 않는다 (빈 목록).
    """
    report = completion.get("report") if completion.get("runStatus") == "SUCCEEDED" else None
    if not report:
        return []
    results = {item.get("resultId"): item for item in evidence.get("results") or []}
    flags: list[dict] = []
    for finding in report.get("findings") or []:
        code = finding.get("violationCode")
        cited = [results.get(source.get("evidenceId")) or {} for source in finding.get("sources") or []]
        cited_ids = [source.get("evidenceId") for source in finding.get("sources") or []]
        laws = [(rid, item) for rid, item in zip(cited_ids, cited) if item.get("evidenceType") == "LEGAL_PROVISION"]

        if finding.get("decision") == "UNSUITABLE":
            if not laws:
                flags.append(_flag("UNSUITABLE_WITHOUT_LAW", "부적합 판정인데 인용한 법령 근거가 없습니다."))
            mismatched = [rid for rid, item in laws if item.get("allowedCodes") and code not in item["allowedCodes"]]
            if code and mismatched:
                flags.append(_flag("CODE_NOT_IN_CITED_LAW",
                                   f"판정 위반 유형 {code}에 해당하지 않는 조항이 근거로 함께 인용되었습니다.", mismatched))

        # 법령·사례 원문을 따옴표로 인용한 경우는 광고 표현이 아니므로 빼고 본다 (근거마다 따로 맞춰 본다)
        sources = [f"{item.get('citation') or ''} {item.get('quote') or ''} {item.get('factText') or ''}"
                   for item in results.values()]
        missing = [quote for quote in dict.fromkeys(_QUOTED.findall(finding.get("rationale") or ""))
                   if _is_ad_quote(quote) and not _appears(quote, ad_text) and not any(_appears(quote, source) for source in sources)]
        if missing:
            flags.append(_flag("QUOTE_NOT_IN_AD",
                               "판정 이유가 짚은 표현이 광고 문구에 없습니다: " + ", ".join(f"'{q}'" for q in missing)))

        future = [rid for rid, item in laws if (item.get("effectiveFrom") or "") > as_of]
        if future:
            flags.append(_flag("LAW_NOT_IN_FORCE", f"심의 기준일({as_of}) 뒤에 시행되는 법령이 근거로 인용되었습니다.",
                               future))
        if _extra_checks_on():
            flags.extend(_extra_flags(finding, [*(evidence.get("productFacts") or []), *(evidence.get("declaredFacts") or [])]))
        category = (evidence.get("request") or {}).get("productCategory")
        if _extra_checks_on() and (flag := _clause_not_for_product(finding, category)):
            flags.append(flag)
        if (_nutrient_check_on() and finding.get("decision") == "SUITABLE"
                and category in ("GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD")
                and (name := nutrient_without_amount(ad_text))):
            flags.append(_flag(NUTRIENT_AMOUNT_MISSING,
                               f"영양성분({name})의 기능을 말했지만 함량이 없습니다. 별표 1 제3호 예외에 해당하는지 확인이 필요합니다."))
        title = (evidence.get("request") or {}).get("title") or ""
        if (_preservative_check_on() and finding.get("decision") == "SUITABLE"
                and (food := banned_preservative_claim(ad_text, title))):
            flags.append(_flag(PRESERVATIVE_CLAIM,
                               f"보존료를 쓸 수 없는 식품({food})에 보존료가 없다고 내세웠습니다. "
                               "「식품등의 부당한 표시 또는 광고의 내용 기준」 제2조제3호나목에 해당하는지 확인이 필요합니다."))
        if _preservative_check_on() and finding.get("decision") == "SUITABLE" and preservative_term(ad_text):
            flags.append(_flag(PRESERVATIVE_TERM,
                               "광고에 '방부제'라는 말을 썼습니다. 「식품첨가물의 기준 및 규격」에 없는 명칭이라 "
                               "「식품등의 부당한 표시 또는 광고의 내용 기준」 제2조제3호사목에 해당하는지 확인이 필요합니다."))
    return flags


EMPHASIS_INFO = {
    "원재료": ("MAIN_INGREDIENT", "원재료", "강조할 원재료 정보가 필요합니다."),
    "맛": ("PRODUCT_FEATURE", "제품 특징", "강조할 맛·제품 특징 정보가 필요합니다."),
    "섭취 편의": ("INTAKE_METHOD", "섭취 방법", "강조할 섭취 방법 정보가 필요합니다."),
    "제조 방식": ("ORIGIN_MANUFACTURING", "원산지·제조", "강조할 원산지·제조 정보가 필요합니다."),
    "제품 특징": ("PRODUCT_FEATURE", "제품 특징", "강조할 제품 특징 정보가 필요합니다."),
}


def needed_info(job: ReviewJob) -> list[dict]:
    """주원료와 강조 내용별로 추천에 필요한 제품 정보를 확인한다."""
    info = getattr(job, "additional_product_info", None) or {}
    points = getattr(job, "emphasis_points", None) or []
    known = {key for key, value in info.items() if value} if isinstance(info, dict) else set()
    if job.main_ingredients:
        known.add("MAIN_INGREDIENT")
    known |= skipped_info(job)  # [이 내용 빼고 추천받기]로 뺀 정보는 다시 묻지 않는다
    missing = []
    for point in points:
        requirement = EMPHASIS_INFO.get(point)
        if requirement and requirement[0] not in known:
            code, label, reason = requirement
            missing.append({"code": code, "label": label, "reason": reason})
    if not missing and "MAIN_INGREDIENT" not in known and not points:
        missing.append({"code": "MAIN_INGREDIENT", "label": "원재료", "reason": "추천 문구를 만들려면 원재료 정보가 필요합니다."})
    return missing
