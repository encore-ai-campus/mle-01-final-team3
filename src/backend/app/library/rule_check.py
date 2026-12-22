"""적합 보고서가 법무로 넘어올 때 사용 중인 사내 규칙과 대조한다. AI를 쓰지 않는 글자 비교다.

- 띄어쓰기와 대소문자는 무시한다 ("면역력을 높여" = "면역력을높여"). 뜻만 같은 표현은 잡지 못한다.
- 결과는 AI 판정을 바꾸지 않는다. 대조가 실패해도 보고서 저장과 법무 접수는 그대로 진행한다.
"""

import logging
import unicodedata

from sqlalchemy import or_, select
from sqlalchemy.orm import Session as DbSession

from app.core.security import utcnow
from app.models import CompanyRule, LegalSubmission, Report, Review, RuleCheck

logger = logging.getLogger(__name__)

ACTIVE = "ACTIVE"
DONE, FAILED = "DONE", "FAILED"


def rule_code(number: int | None) -> str | None:
    return f"R-{number}" if number else None


def _squeeze(text: str) -> tuple[str, list[int]]:
    """띄어쓰기를 빼고 소문자로 바꾼 글과, 그 글자마다 원문의 몇 번째 글자인지."""
    chars, positions = [], []
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFKC", ch).lower():
            if not c.isspace():
                chars.append(c)
                positions.append(i)
    return "".join(chars), positions


def find_phrases(text: str, phrases: list[str]) -> list[dict]:
    """문구에 들어 있는 표현과 문구에 실제로 적힌 글자 [{phrase, text}]. 겹치면 긴 표현 하나만, 문구에 나온 순서대로."""
    squeezed, positions = _squeeze(text)
    found: list[tuple[int, int, str]] = []
    for phrase in sorted(phrases, key=lambda p: len(_squeeze(p)[0]), reverse=True):
        needle = _squeeze(phrase)[0]
        at = squeezed.find(needle) if needle else -1
        while at >= 0:
            end = at + len(needle)
            # "1위"가 "11위"에 걸리지 않게 숫자가 이어지면 다른 표현으로 본다
            cut_number = (needle[0].isdigit() and squeezed[at - 1:at].isdigit()) or (needle[-1].isdigit() and squeezed[end:end + 1].isdigit())
            if not cut_number:
                if not any(at < e and s < end for s, e, _ in found):
                    found.append((at, end, phrase))
                break
            at = squeezed.find(needle, at + 1)
    return [{"phrase": phrase, "text": text[positions[s]:positions[e - 1] + 1]} for s, e, phrase in sorted(found)]


def check_text(text: str, rules: list[CompanyRule]) -> list[dict]:
    """규칙마다 결과 1개. 걸린 규칙이 앞, 그다음 번호가 큰(최근) 규칙부터."""
    results = []
    for rule in sorted(rules, key=lambda r: r.number or 0, reverse=True):
        matches = find_phrases(text, rule.phrases)
        results.append({
            "ruleId": rule.id, "code": rule_code(rule.number), "rule": rule.rule, "lawRefs": rule.law_refs,
            "hit": bool(matches), "matches": matches,
        })  # fmt: skip
    return sorted(results, key=lambda r: not r["hit"])


def save_rule_check(db: DbSession, submission_id: str) -> RuleCheck:
    """대조하고 결과를 저장한다(이미 있으면 바꾼다). commit은 호출한 쪽에서. 실패하면 FAILED로 남긴다."""
    try:
        with db.begin_nested():  # 여기서 난 DB 오류가 보고서 저장까지 되돌리지 않게 따로 묶는다
            text, category = db.execute(
                select(Report.reviewed_text, Review.product_category)
                .join(LegalSubmission, LegalSubmission.report_run_id == Report.run_id)
                .join(Review, Review.id == LegalSubmission.review_id)
                .where(LegalSubmission.id == submission_id)
            ).one()
            rules = db.scalars(
                select(CompanyRule).where(
                    CompanyRule.status == ACTIVE,
                    or_(CompanyRule.product_category.is_(None), CompanyRule.product_category == category),
                )
            ).all()
            check = RuleCheck(submission_id=submission_id, status=DONE, results=check_text(text, list(rules)), checked_at=utcnow())
            check = db.merge(check)
    except Exception:
        logger.exception("사내 규칙 대조 실패 submissionId=%s", submission_id)
        check = db.merge(RuleCheck(submission_id=submission_id, status=FAILED, results=[], checked_at=utcnow()))
    return check


def rule_check_view(check: RuleCheck | None) -> dict | None:
    return {"status": check.status, "results": check.results} if check else None
