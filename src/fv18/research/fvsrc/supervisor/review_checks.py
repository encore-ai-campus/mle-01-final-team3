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
6. PRODUCT_FACT_UNVERIFIED: 인정번호를 낸 건강기능식품인데 제품 사실을 원문에서 확인하지 못했다 (판정 검증에서 표시).
7. PRODUCT_INGREDIENT_UNCONFIRMED: 주원료 없이 인정번호로 확인한 공식 원료 사실을 두고 적합 판정했다. 제품에 그 원료가
   들어 있는지와 함량·인정 조건은 확인하지 않았다 (판정 검증에서 표시).


판정 이유 점검 (rationale_flags, CP38-2). 그래프를 켜지 않아도 도는 판정 검증(fixed_review)에서 붙인다.
8. RATIONALE_DECISION_CONFLICT: 이유의 조항 결론이 판정과 반대다 (부적합인데 "해당하지 않는다"뿐, 적합인데 "해당한다"뿐)
9. RATIONALE_CODE_MISMATCH: 이유가 "해당한다"고 한 별표 1 조항이 판정 위반 코드와 다르다
10. RATIONALE_CLAUSE_UNVERIFIED: 이유가 모델에 준 근거에 없는 별표 1 조항(또는 없는 조항)을 말한다
이유 문장은 지우거나 고치지 않고 판정도 바꾸지 않는다. 조항 번호와 설명 내용이 맞는지(예: 라목을 쓰고 다목 내용을 설명)는
낱말 규칙으로 판단할 수 없어 보지 않는다.

표시 한 건: {"rule": 규칙 이름, "message": 법무팀이 읽을 문장, "evidenceIds": 관련 근거}
"""
import re
from difflib import SequenceMatcher

from .report_basis import model_reason
from .review_jobs import ReviewJob
from .suggestion_info import guide_intake_ingredient, skipped_info
from .violation_codes import VIOLATION_CODES

CHECKS_VERSION = "checks-v3"
FLAG_RATE_LIMIT = 0.2
LAW_VALIDITY_UNKNOWN = "LAW_VALIDITY_UNKNOWN"
PRODUCT_FACT_UNVERIFIED = "PRODUCT_FACT_UNVERIFIED"
PRODUCT_INGREDIENT_UNCONFIRMED = "PRODUCT_INGREDIENT_UNCONFIRMED"
RATIONALE_DECISION_CONFLICT = "RATIONALE_DECISION_CONFLICT"
RATIONALE_CODE_MISMATCH = "RATIONALE_CODE_MISMATCH"
RATIONALE_CLAUSE_UNVERIFIED = "RATIONALE_CLAUSE_UNVERIFIED"
RULES = ("CODE_NOT_IN_CITED_LAW", "QUOTE_NOT_IN_AD", "LAW_NOT_IN_FORCE", "UNSUITABLE_WITHOUT_LAW",
         LAW_VALIDITY_UNKNOWN, PRODUCT_FACT_UNVERIFIED,
         PRODUCT_INGREDIENT_UNCONFIRMED,
         RATIONALE_DECISION_CONFLICT, RATIONALE_CODE_MISMATCH, RATIONALE_CLAUSE_UNVERIFIED)

_CLAUSE = re.compile(r"별표\s*1\s*제\s*(\d+)\s*호\s*(?:([가-하])\s*목)?")
# 결론 문장에서는 "별표 1" 없이 "제1호가목"이라고도 쓴다. 법 조문("제8조 제1항 제3호")은 뺀다
_CONCLUDED = re.compile(r"(?<!항)(?<!항 )제\s*(\d+)\s*호\s*(?:([가-하])\s*목)?")
_SENTENCE = re.compile(r"(?<=\.)\s+")
_DENIES = re.compile(r"(?:해당|위반)(?:하|되)지\s*(?:는\s*)?않|해당\s*(?:사항\s*)?없")
_AFFIRMS = re.compile(r"(?:해당|위반)(?:한다|합니다|함|된다|됩니다|하므로|되므로|하며|되며)")
_ABOUT_CLAUSE = re.compile(r"제\s*\d+\s*호|위반|부당")
_EXCEPTION = re.compile(r"단서|예외|제외")  # 예외에 "해당한다/않는다"는 결론이 반대 방향이라 세지 않는다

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


# 별표 1 원문에는 '목'이 있지만 위반 코드는 호 단위인 것 (제3호의 제외 사항, 제8호)
_UNSPLIT_ITEMS = ("3-가", "3-나", "3-다", "3-라", "8-가", "8-나")


def _codes(text: str, pattern: re.Pattern = _CLAUSE) -> list[str]:
    return [f"{number}-{letter}" if letter else number for number, letter in pattern.findall(text)]


def _exists(clause: str) -> bool:
    """별표 1 원문에 있는 조항인지."""
    return (clause in VIOLATION_CODES or clause in _UNSPLIT_ITEMS
            or any(code.startswith(clause + "-") for code in VIOLATION_CODES))


def _covers(clause: str, codes: set[str]) -> bool:
    """clause(제1호 또는 1-다)가 codes에 있는지. 호만 쓰면 그 호의 목, 목을 쓰면 호 전체 근거도 인정한다."""
    if clause in codes:
        return True
    if "-" in clause:
        return clause.split("-")[0] in codes
    return any(code.startswith(clause + "-") for code in codes)


def rationale_flags(rationale: str, decision: str, code: str | None, allowed: set[str]) -> list[dict]:
    """판정 이유와 판정·코드·근거가 어긋나는지. allowed는 모델에 준 근거의 allowedCodes를 모은 것이다."""
    flags: list[dict] = []
    sentences = [s for s in _SENTENCE.split(rationale or "") if _ABOUT_CLAUSE.search(s) and not _EXCEPTION.search(s)]
    denied = [s for s in sentences if _DENIES.search(s)]
    affirmed = [s for s in sentences if _AFFIRMS.search(s)]
    if decision == "UNSUITABLE" and denied and not affirmed:
        flags.append(_flag(RATIONALE_DECISION_CONFLICT,
                           "판정은 부적합인데 판정 이유는 조항에 해당하지 않는다고 적혀 있습니다. 판정을 다시 확인해야 합니다."))
    if decision == "SUITABLE" and affirmed and not denied:
        flags.append(_flag(RATIONALE_DECISION_CONFLICT,
                           "판정은 적합인데 판정 이유는 조항에 해당한다고 적혀 있습니다. 판정을 다시 확인해야 합니다."))
    named = [c for s in affirmed if not _DENIES.search(s) for c in _codes(s, _CONCLUDED) if _exists(c)]
    if decision == "UNSUITABLE" and code and named and not any(
            c == code or code.startswith(c + "-") or c.startswith(code + "-") for c in named):
        flags.append(_flag(RATIONALE_CODE_MISMATCH,
                           f"판정 위반 유형 {code}와 판정 이유가 해당한다고 한 조항({', '.join(dict.fromkeys(named))})이 다릅니다."))
    unseen = [c for c in dict.fromkeys(_codes(rationale or ""))
              if not _exists(c) or (c != code and not _covers(c, allowed))]
    if unseen:
        unknown = [c for c in unseen if not _exists(c)]
        flags.append(_flag(RATIONALE_CLAUSE_UNVERIFIED,
                           ("판정 이유가 별표 1에 없는 조항을 말합니다: " + ", ".join(unknown)) if unknown else
                           ("판정 이유가 검색 근거에 없는 별표 1 조항을 말합니다. 조항 원문과 대조해야 합니다: "
                            + ", ".join(unseen))))
    return flags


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
        reason = model_reason(finding.get("rationale")) or ""  # 붙인 조항 원문은 빼고 모델 문장만 본다
        missing = [quote for quote in dict.fromkeys(_QUOTED.findall(reason))
                   if _is_ad_quote(quote) and not _appears(quote, ad_text) and not any(_appears(quote, source) for source in sources)]
        if missing:
            flags.append(_flag("QUOTE_NOT_IN_AD",
                               "판정 이유가 짚은 표현이 광고 문구에 없습니다: " + ", ".join(f"'{q}'" for q in missing)))

        future = [rid for rid, item in laws if (item.get("effectiveFrom") or "") > as_of]
        if future:
            flags.append(_flag("LAW_NOT_IN_FORCE", f"심의 기준일({as_of}) 뒤에 시행되는 법령이 근거로 인용되었습니다.",
                               future))
    return flags


EMPHASIS_INFO = {
    "원재료": ("MAIN_INGREDIENT", "주원료", "강조할 주원료 정보가 필요합니다."),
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
        missing.append({"code": "MAIN_INGREDIENT", "label": "주원료", "reason": "추천 문구를 만들려면 주원료 정보가 필요합니다."})
    return guide_intake_ingredient(job, missing)
