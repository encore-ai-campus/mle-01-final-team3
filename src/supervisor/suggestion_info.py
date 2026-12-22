"""추천 최종 검사에서 모든 후보가 빠졌을 때 NEEDS_INFO로 안내할지 정한다 (가드레일 담당 기준, 2026-12-22).

자체 추천(suggestion.evaluate_suggestion)과 챗봇 추천(chatbot_agent.ChatbotAgent)이 같은 규칙을 쓴다.

결과 처리 기준
- 검증을 통과한 추천이 하나라도 있으면 SUGGESTED (이 모듈을 쓰지 않는다)
- 모든 후보가 빠졌고, 빠진 이유가 전부 "필요한 제품 정보의 누락"이면 NEEDS_INFO
- 법령 위반(판정 모델 재심의 부적합), 증빙이 필요한 주장, 기존 제품 정보와의 불일치 등이 하나라도 있으면 SUGGESTION_UNSAFE
- 사용자가 [이 내용 빼고 추천받기]로 뺀 정보(skippedInfo)는 다시 묻지 않는다 → SUGGESTION_UNSAFE

최종 검사(규칙) 결과 형식 (CP35 가드레일 최종 검사와 맞출 연결 지점)
    final_check(작업, 추천 문구) → 걸린 문제 목록. 비어 있으면 통과
    문제 하나: {"code": "NEW_FACT", "neededInfo": "ORIGIN_MANUFACTURING", "conflict": False}
    - code: 최종 검사 사유 코드
    - neededInfo: 최종 검사가 확인한 "부족한 제품 정보" 항목. 사유 코드만으로 짐작하지 않는다
    - conflict: 제품 정보가 이미 있는데 추천 문구와 맞지 않으면 True (정보 부족이 아니라 검증 실패)
    규칙 이름(문자열)만 오면 describe_problems()가 추천 문구와 등록된 제품 정보로 부족한 정보·불일치를 정한다 (임시 규칙).
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

# 백엔드 NeededInfoCode와 같은 5개 (src/backend/app/reviews/schemas.py)
NEEDED_INFO = {
    "MAIN_INGREDIENT": ("주원료", "추천 문구에 쓸 주원료 정보가 필요합니다."),
    "APPROVED_FUNCTION": ("인정 기능성", "건강기능식품의 인정번호·원료명·인정받은 기능성 정보가 필요합니다."),
    "PRODUCT_FEATURE": ("제품 특징", "추천 문구에 쓴 제품 특징·함량·용량을 확인할 정보가 필요합니다."),
    "INTAKE_METHOD": ("섭취 방법", "추천 문구에 쓴 섭취량·섭취 횟수를 확인할 정보가 필요합니다."),
    "ORIGIN_MANUFACTURING": ("원산지·제조", "추천 문구에 쓴 원산지·제조 방식을 확인할 정보가 필요합니다."),
}

# 정보를 보완하면 해결되는 (사유 코드, 부족한 정보) 짝. 이 표에 없는 짝은 정보 부족으로 보지 않는다
# MISSING_INGREDIENT: "원재료 정보 부족"의 코드 이름은 CP35 최종 검사에서 확정되면 맞춘다
FILLABLE = {
    ("NEW_FACT", "ORIGIN_MANUFACTURING"),  # 원산지·제조 방식
    ("NEW_FACT", "PRODUCT_FEATURE"),  # 무첨가·제품 특징
    ("NEW_NUMBER", "PRODUCT_FEATURE"),  # 함량·용량
    ("NEW_NUMBER", "INTAKE_METHOD"),  # 섭취량·섭취 횟수
    ("MISSING_INGREDIENT", "MAIN_INGREDIENT"),  # 원재료 정보 부족
    ("NEW_FUNCTION", "APPROVED_FUNCTION"),  # 건강기능식품 인정 기능성 (건강기능식품만)
}
HEALTH_FUNCTIONAL_FOOD = "HEALTH_FUNCTIONAL_FOOD"

# 최종 검사 사유를 화면에 쓸 짧은 제외 사유로 바꾼다 (문구·제품 정보는 인용하지 않는다)
REASONS = {
    "DISEASE": "질병의 예방·치료로 읽힐 수 있는 표현이 있습니다.",
    "ABSOLUTE": "최고·1위·보장 같은 단정 표현이 있습니다.",
    "UNVERIFIED": "별도 증빙이 필요한 인증·특허·임상·전문가 추천 표현이 있습니다.",
    "NEW_PROOF": "확인되지 않은 후기·인기 표현이 있습니다.",
    "PERSONAL_INFO": "개인정보가 들어 있습니다.",
    "INSTRUCTION": "허용되지 않는 요청이나 지시가 들어 있습니다.",
}
MISSING_REASON = "확인되지 않은 제품 정보가 있습니다."
# 이미 본 문구를 다시 낸 것. 새 판단이 아니므로 NEEDS_INFO 판단에 넣지 않는다 (막지도, 근거로 삼지도 않는다)
DUPLICATE_REASON = "이전 문구와 같은 표현이 있습니다."
CONFLICT_REASON = "등록된 제품 정보와 맞지 않는 표현이 있습니다."
OTHER_REASON = "심의 기준에 맞지 않는 표현이 있습니다."

NEEDS_INFO_AFTER_CHECK = ("추천 문구에 필요한 제품 정보가 없어 검증을 통과하지 못했습니다. "
                          "필요한 정보를 입력하거나, 이 내용을 빼고 추천받아 주세요.")


def skipped_info(source: Any) -> set[str]:
    """[이 내용 빼고 추천받기]로 뺀 정보 코드. 정해진 5개 코드만 받는다 (가드레일이 검사하지 않는 칸이라 자유 글은 버린다)."""
    if isinstance(source, Mapping):
        values = source.get("skippedInfo", source.get("skipped_info"))
    else:
        values = getattr(source, "skipped_info", None)
        if values is None:
            values = getattr(source, "skippedInfo", None)
    if not isinstance(values, (list, tuple, set)):
        return set()
    return {value for value in values if isinstance(value, str) and value in NEEDED_INFO}


def _field(problem: Any, *names: str) -> Any:
    for name in names:
        if isinstance(problem, Mapping) and name in problem:
            return problem[name]
        if hasattr(problem, name):
            return getattr(problem, name)
    return None


def fillable_gaps(problems: Iterable[Any], product_category: str | None, skipped: set[str]) -> list[str] | None:
    """후보 하나의 최종 검사 문제가 모두 "정보를 보완하면 해결되는 누락"이면 부족한 정보 코드들, 아니면 None."""
    gaps: list[str] = []
    for problem in problems:
        code = _field(problem, "code")
        needed = _field(problem, "neededInfo", "needed_info")
        if _field(problem, "conflict") or (code, needed) not in FILLABLE:
            return None  # 불일치, 증빙 필요, 법령 위반 표현, 형식을 알 수 없는 문제
        if needed == "APPROVED_FUNCTION" and product_category != HEALTH_FUNCTIONAL_FOOD:
            return None
        if needed in skipped:
            return None  # 사용자가 이미 빼기로 한 정보는 같은 코드로 다시 묻지 않는다
        if needed not in gaps:
            gaps.append(needed)
    return gaps or None


def problems_reason(problems: Sequence[Any]) -> str:
    """후보 하나를 뺀 이유 한 줄. 정보 부족보다 고쳐야 하는 표현을 먼저 알린다."""
    for problem in problems:
        code = problem if isinstance(problem, str) else _field(problem, "code")
        if code in REASONS:
            return REASONS[code]
    for problem in problems:
        if not isinstance(problem, str) and _field(problem, "conflict"):
            return CONFLICT_REASON
    for problem in problems:
        if not isinstance(problem, str) and _field(problem, "neededInfo", "needed_info"):
            return MISSING_REASON
    return OTHER_REASON


# ── 임시 규칙: 최종 검사가 규칙 이름만 줄 때 부족한 정보·불일치를 Agent가 정한다 ─────────────────────────────
# PR #276의 check_suggestion()은 ("NEW_FACT", ...)처럼 규칙 이름만 돌려준다. 상세 결과({code, neededInfo, conflict})를
# 주게 되면 이 부분은 쓰지 않는다. 표현 패턴은 src/guardrail/suggestion_check.py(PR #276)의 _ORIGIN·FACT_RE·_QUANTITY와
# 같은 기준으로 옮겨 왔다. 그 PR이 합쳐지면 여기 사본 대신 그 모듈의 공개 패턴을 가져다 쓴다.
ORIGIN_RE = re.compile(r"(?<![가-힣])(국산|국내산|한국산|미국산|중국산|일본산|호주산|뉴질랜드산|제주산|수입산)")
# 제조 방식 → ORIGIN_MANUFACTURING, 무첨가·천연 → PRODUCT_FEATURE (suggestion_check.FACT_RE를 둘로 나눈 것)
MANUFACTURING_RE = re.compile(r"수제|직접\s*(?:재배|수확)|저온\s*(?:추출|착즙|압착)")
FEATURE_FACT_RE = re.compile(
    r"(?:(?:설탕|당류|방부제|색소|첨가물|카페인)\s*)?(?:무\s*(?:첨가|설탕|가당|방부제|색소|카페인)|무첨가)|"
    r"(?:설탕|당류|방부제|색소|첨가물|카페인)\s*(?:없(?:이|는|음|어)|제로)|제로\s*(?:슈거|슈가|칼로리)|천연")
# 숫자 + 단위. 섭취 단위면 INTAKE_METHOD, 그 밖(함량·용량·비율 등)은 PRODUCT_FEATURE
QUANTITY_RE = re.compile(
    r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*(억|만|천(?![가-힣]))?\s*"
    r"((?:kg|mg|μg|mcg|ug|g|ml|l|kcal|cfu|iu)(?![a-z])|%|킬로그램|밀리그램|마이크로그램|그램|밀리리터|리터|퍼센트|"
    r"개월|주일|시간|분|초|일|주|년|회|번|개|포|병|정|캡슐|스틱|팩|잔|배|살|세|가지|종|단계|명|원)?", re.I)
INTAKE_UNITS = {"회", "번", "포", "병", "정", "캡슐", "스틱", "팩", "잔"}
INTAKE_CONTEXT = re.compile(r"하루|1\s*일|매일|섭취|복용|드세요|드시")


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _product_info(job: Any) -> dict[str, str]:
    info = getattr(job, "additional_product_info", None)
    if info is None:
        info = getattr(job, "additionalProductInfo", None)
    return {k: v for k, v in info.items() if isinstance(v, str) and v.strip()} if isinstance(info, Mapping) else {}


def _evidence(job: Any) -> list[str]:
    """최종 검사가 근거로 보는 제품 정보: 제품명·주원료·인정번호·추가 제품 정보."""
    values = [getattr(job, "title", None), *(getattr(job, "main_ingredients", None) or []),
              getattr(job, "recognition_no", None), *_product_info(job).values()]
    return [v for v in values if isinstance(v, str) and v.strip()]


def _filled(job: Any) -> set[str]:
    filled = set(_product_info(job))
    if getattr(job, "main_ingredients", None):
        filled.add("MAIN_INGREDIENT")
    return filled


def _gap(code: str, needed: str, filled: set[str]) -> dict:
    # 부족하다고 나온 항목이 이미 입력돼 있으면 정보 부족이 아니라 불일치(검증 실패)다.
    # 인정 기능성처럼 입력 글만으로는 통과할 수 없는 항목을 같은 코드로 다시 묻는 반복도 여기서 끊는다
    return {"code": code, "neededInfo": needed, "conflict": needed in filled}


def _fact_gaps(text: str, evidence: list[str], filled: set[str]) -> list[dict]:
    joined = _squash(" ".join(evidence))
    gaps = []
    origins = {m.group(1) for m in ORIGIN_RE.finditer(text)}
    if origins - {m.group(1) for value in evidence for m in ORIGIN_RE.finditer(value)}:
        # 제품 정보에 원산지가 있는데 다른 원산지를 쓴 경우도 불일치다 ("중국산 여주" → "국산 여주")
        stated = any(ORIGIN_RE.search(value) for value in evidence)
        gaps.append({**_gap("NEW_FACT", "ORIGIN_MANUFACTURING", filled), "conflict": stated or "ORIGIN_MANUFACTURING" in filled})
    elif origins:
        # 같은 원산지가 제품 정보에 있는데도 걸렸다: 다른 대상에 붙인 것 ("국산 보리" → "국산 원료"). 보완할 정보가 아니다
        gaps.append({"code": "NEW_FACT", "neededInfo": "ORIGIN_MANUFACTURING", "conflict": True})
    if any(_squash(m.group()) not in joined for m in MANUFACTURING_RE.finditer(text)):
        gaps.append(_gap("NEW_FACT", "ORIGIN_MANUFACTURING", filled))
    if any(_squash(m.group()) not in joined for m in FEATURE_FACT_RE.finditer(text)):
        gaps.append(_gap("NEW_FACT", "PRODUCT_FEATURE", filled))
    return gaps


def _number_gaps(text: str, evidence: list[str], filled: set[str]) -> list[dict]:
    joined = _squash(" ".join(evidence)).lower()
    needed = []
    for m in QUANTITY_RE.finditer(re.sub(r"365\s*일", " ", text)):
        if _squash(m.group()).lower() in joined:
            continue  # 제품 정보에 같은 수치가 있다
        unit = (m.group(3) or "").lower()
        before = text[max(0, m.start() - 8):m.start()]
        code = "INTAKE_METHOD" if unit in INTAKE_UNITS or (not unit and INTAKE_CONTEXT.search(before)) else "PRODUCT_FEATURE"
        if code not in needed:
            needed.append(code)
    return [_gap("NEW_NUMBER", code, filled) for code in needed]


def describe_problems(job: Any, text: str, problems: Iterable[Any],
                      confirmed_facts: Sequence[Any] | None = None) -> list[Any]:
    """최종 검사 결과를 {code, neededInfo, conflict} 목록으로 바꾼다. 이미 상세 형식이면 그대로 둔다.

    규칙 이름만 왔을 때 (임시 규칙)
    - NEW_FACT: 원산지·제조 방식 표현 → ORIGIN_MANUFACTURING, 무첨가·천연 표현 → PRODUCT_FEATURE
    - NEW_NUMBER: 섭취 단위(포·병·회 등) → INTAKE_METHOD, 함량·용량 단위 → PRODUCT_FEATURE
    - NEW_FUNCTION: 건강기능식품이고 확인된 인정 기능성(confirmed_facts)이 없을 때만 APPROVED_FUNCTION.
      확인된 인정 기능성이 있는데 걸렸다면 인정 범위를 넘은 표현이라 불일치다
    - 문구에서 해당 표현을 찾지 못하면 부족한 정보를 정하지 않는다 (정보 부족으로 보지 않는다)
    - 그 밖의 규칙(UNVERIFIED·NEW_PROOF·DISEASE·ABSOLUTE 등)은 {code}만 남긴다
    """
    evidence, filled = _evidence(job), _filled(job)
    described: list[Any] = []
    for problem in problems:
        if not isinstance(problem, str):
            described.append(problem)
            continue
        if problem == "NEW_FACT":
            described.extend(_fact_gaps(text, evidence, filled) or [{"code": problem}])
        elif problem == "NEW_NUMBER":
            described.extend(_number_gaps(text, evidence, filled) or [{"code": problem}])
        elif problem == "NEW_FUNCTION" and getattr(job, "product_category", None) == HEALTH_FUNCTIONAL_FOOD:
            gap = _gap(problem, "APPROVED_FUNCTION", filled)
            described.append({**gap, "conflict": gap["conflict"] or bool(confirmed_facts)})
        else:
            described.append({"code": problem})
    return described


def run_final_check(final_check: Callable[[Any, str], Iterable[Any]] | None, job: Any, text: str,
                    confirmed_facts: Sequence[Any] | None = None) -> list[Any]:
    """최종 검사를 돌려 상세 문제 목록을 만든다. 검사가 없거나 통과하면 빈 목록."""
    if final_check is None:
        return []
    problems = list(final_check(job, text) or ())
    return describe_problems(job, text, problems, confirmed_facts) if problems else []


def needed_info_items(codes: Iterable[str]) -> list[dict[str, str]]:
    """기존 neededInfo 형식 [{code, label, reason}]."""
    items, seen = [], set()
    for code in codes:
        if code in NEEDED_INFO and code not in seen:
            seen.add(code)
            label, reason = NEEDED_INFO[code]
            items.append({"code": code, "label": label, "reason": reason})
    return items


class ExclusionLog:
    """후보마다 빠진 이유를 모은다. 정보 누락만으로 빠진 후보와 그 밖의 이유로 빠진 후보를 구분한다."""

    def __init__(self, product_category: str | None, skipped: set[str]) -> None:
        self.product_category = product_category
        self.skipped = skipped
        self.gaps: list[str] = []
        self.other = 0
        self.missing = 0

    def other_reason(self) -> None:
        """판정 모델 부적합, 중복, 규칙 위반, 검증 불가 등 정보 보완으로 해결되지 않는 이유."""
        self.other += 1

    def final_check(self, problems: Sequence[Any]) -> str:
        """최종 검사에 걸린 후보 하나를 기록하고 화면용 제외 사유를 돌려준다."""
        gaps = fillable_gaps(problems, self.product_category, self.skipped)
        if gaps is None:
            self.other += 1
        else:
            self.missing += 1
            self.gaps.extend(code for code in gaps if code not in self.gaps)
        return problems_reason(problems)

    def needed_info(self, total_excluded: int | None = None) -> list[dict[str, str]]:
        """모든 후보가 정보 누락만으로 빠졌으면 neededInfo, 아니면 빈 목록 (SUGGESTION_UNSAFE 유지).

        total_excluded: 제외 사유를 한곳(목록)에 모으는 쪽은 중복(DUPLICATE_REASON)을 뺀 개수를 준다. 최종 검사로
        기록하지 않은 나머지는 모두 정보 보완으로 해결되지 않는 이유로 본다 (other_reason()을 일일이 부르지 않아도 된다).
        """
        other = self.other if total_excluded is None else total_excluded - self.missing
        if other > 0 or not self.missing:
            return []
        return needed_info_items(self.gaps)
