"""보고서의 판단 근거(findings[].rationale)를 검증한 값으로 조립한다. 모델 호출은 없다.

검토 요약(summary)은 모델 문장 그대로 두고, 판단 근거에는 인용한 조항 이름·원문, 확인된 인정 기능성을 앞에 붙인다.
붙이는 값은 모두 판정에 넘긴 검증 근거에서 가져온다. 모델이 인용하지 않은 조항을 여기서 고르지 않는다.
조립한 글은 화면·PDF용이다. 입력 검사·추천 프롬프트·판정 점검은 model_reason()으로 모델 문장만 다시 꺼내 쓴다.
"""
from __future__ import annotations

import re
from typing import Any

from fvsrc.guardrail.output_privacy import contains_sensitive_output

_REASON = "\n[적용 이유] "
_HEADS = ("[적용 조항] ", "[검토한 조항] ", "[인용 조항] ")
NO_CITED_LAW = "[인용 조항] 이번 판정에서 인용한 법령 조항은 없습니다."
MISSING_ITEMS = " (예외 등으로 든 각 항목은 이 조각에 없어 법령 원문에서 확인해야 합니다)"
INGREDIENT_NOTE = "※ 접수한 제품에 이 원료가 들어 있는지와 함량은 확인하지 않았습니다."
_FACT_CONDITIONS = ("인정번호 ", "원료명 ")
_LISTS_ITEMS = re.compile(r"다음 각 (목|호)")


def _line(text: str) -> str:
    return " ".join(text.split())


def _items_missing(quote: str) -> bool:
    """'다음 각 목(호)'라고 하는데 그 목록이 인용한 조각에 없는지."""
    return any(("가." if match[1] == "목" else "1.") not in quote[match.end():]
               for match in _LISTS_ITEMS.finditer(quote))


# 판정 이유가 검색 근거에 없는 조항을 말할 때. 모델 문장을 확정 근거처럼 보이지 않게 한다 (CP46)
CLAUSE_NOTE = "※ 아래 적용 이유에 적힌 별표 1 조항 번호는 이번 검색 근거로 확인하지 못했습니다. 확정 근거가 아닙니다."
SUMMARY_CLAUSE_NOTE = " (적힌 조항 번호는 검색 근거로 확인하지 못했습니다.)"


def with_basis(finding: dict, facts: list[Any], *, unconfirmed: bool = False, unverified_clause: bool = False,
               prompt: str = "") -> str:
    """finding의 모델 판정 이유 앞에 근거를 붙인 판단 근거.

    finding은 개인정보 보호 검사를 거친 값, facts는 판정에 넘긴 PRODUCT_FACT 근거다.
    붙인 글이 전송 전 검사에 걸리면 심의를 실패시키지 않도록 모델 문장만 돌려준다.
    """
    reason = finding["rationale"]
    head = "[적용 조항] " if finding["decision"] == "UNSUITABLE" else "[검토한 조항] "
    lines: list[str] = []
    for source in finding["sources"]:
        # 위치 표시(별표 1 / 원본 줄 …)는 그대로 적는다. 화면과 PDF가 근거 칸과 같은 이름으로 바꿔 보여 준다
        lines.append(head + _line(source["reference"]))
        quote = _line(source["lawText"])
        lines.append("[원문] " + quote + (MISSING_ITEMS if _items_missing(quote) else ""))
    if not finding["sources"]:
        lines.append(NO_CITED_LAW)
    for fact in facts:
        named = [value for value in fact.conditions if value.startswith(_FACT_CONDITIONS)]
        # 원문 글머리 ․(U+2024)는 PDF 글꼴에 없어 빈칸이 된다
        lines.append("[확인된 인정 기능성] " + _line((fact.fact_text or fact.quote).replace("\u2024", "· "))
                     + (f" ({', '.join(map(_line, named))})" if named else ""))
    if facts and unconfirmed:
        lines.append(INGREDIENT_NOTE)
    if unverified_clause:
        lines.append(CLAUSE_NOTE)
    composed = "\n".join(lines) + _REASON + reason
    return reason if contains_sensitive_output(composed, prompt=prompt) else composed


def model_reason(rationale: Any) -> Any:
    """조립한 판단 근거에서 모델 판정 이유만 꺼낸다. 조립하지 않은 값(예전 보고서 등)은 그대로 돌려준다."""
    if isinstance(rationale, str) and rationale.startswith(_HEADS) and _REASON in rationale:
        return rationale.split(_REASON, 1)[1]
    return rationale


def without_basis(report: dict | None) -> dict | None:
    """받은 이전 보고서의 판단 근거를 모델 문장으로 되돌린 사본. 바꿀 것이 없으면 받은 값 그대로다."""
    findings = report.get("findings") if isinstance(report, dict) else None
    if not isinstance(findings, list):
        return report
    restored = [{**item, "rationale": model_reason(item["rationale"])} if isinstance(item, dict) and "rationale" in item
                else item for item in findings]
    return report if restored == findings else {**report, "findings": restored}
