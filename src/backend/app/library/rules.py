"""자료실 사례 모아보기·사내 규칙 API (법무 담당자만). 시안 RC-1~5, RR-1~10.

GET   /library/cases                    사례 모아보기: 법무가 의견을 보낸 보고서
GET   /library/rules                    승인 기다리는 초안 + 규칙 목록
GET   /library/rules/{ruleId}           초안·규칙 상세: 근거 사례와 이 규칙에 걸린 보고서
PATCH /library/rules/{ruleId}           승인된 규칙 [고치기]
POST  /library/rules/{ruleId}/retry     [다시 만들기]
POST  /library/rules/{ruleId}/approve   [승인] (고친 내용으로 승인할 때도) → R-번호
POST  /library/rules/{ruleId}/drop      [버리기]
POST  /library/rules/{ruleId}/enabled   사용 스위치

초안은 자동으로 생긴다: 법무가 의견을 보내면 뒤에서 비슷한 사례를 찾고, 2건 이상이면 GPT로 초안을 만든다 (auto_draft).
규칙은 AI 판정을 바꾸지 않는다. 승인된 규칙만, 접수되는 적합 보고서와 대조한다 (rule_check.py).
잠금 순서: users → legal_submissions 또는 users → company_rules.
"""

import logging
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import Field, field_validator
from sqlalchemy import and_, delete, func, or_, select, text, union_all, update
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import aliased

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.deps import Lawyer, Staff, get_db, lock_actor
from app.core.errors import ApiError
from app.core.ids import new_id
from app.core.schemas import CamelModel, Text
from app.core.security import utcnow
from app.core.times import to_kst
from app.library.drafting import PHRASES_MAX, RULE_MAX, DraftCase, DraftFailed, NoCommonReason, clean_phrases, make_draft
from app.library.rule_check import find_phrases, rule_code
from app.library.similar import is_fine, similar_to
from app.notifications.service import notify
from app.models import CompanyRule, CompanyRuleCase, LegalSubmission, Report, Review, RuleCheck, User
from app.reviews import codes as C
from app.reviews.state import user_ref

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/library")

MAKING, FAILED, DRAFT, DROPPED, ACTIVE, OFF = "MAKING", "FAILED", "DRAFT", "DROPPED", "ACTIVE", "OFF"
CASES_MAX = 10  # 초안 하나에 보내는 사례 수
POOL_MAX = 200  # 비슷한 사례를 찾아볼 최근 의견 수
Category = Literal["HEALTH_FUNCTIONAL_FOOD", "GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"]


# ---------- 요청 모델 ----------


class RuleBody(CamelModel):
    rule: Annotated[Text, Field(max_length=RULE_MAX)]
    product_category: Category | None  # null이면 전체 분류
    phrases: Annotated[list[Text], Field(min_length=1, max_length=PHRASES_MAX)]
    law_refs: Annotated[list[Annotated[Text, Field(max_length=200)]], Field(max_length=10)]

    @field_validator("phrases")
    @classmethod
    def usable(cls, value: list[str]) -> list[str]:
        cleaned = clean_phrases(value)
        if len(cleaned) != len(set(value)):
            raise ValueError("표현은 2~30자로 적어 주세요.")
        return cleaned


class DropRequest(CamelModel):
    reason: Annotated[str | None, Field(max_length=200)] = None


class EnabledRequest(CamelModel):
    enabled: bool


# ---------- 상태 ----------


def _making_deadline() -> datetime:
    """이보다 먼저 시작한 '만드는 중'은 서버가 꺼지는 등으로 끝나지 못한 것이라 실패로 본다."""
    return utcnow() - timedelta(seconds=settings.rule_draft_timeout_seconds + 60)


def status_of(rule: CompanyRule) -> str:
    return FAILED if rule.status == MAKING and rule.updated_at < _making_deadline() else rule.status


def _is_open():
    """승인을 기다리거나 만드는 중인 초안 (SQL 조건)."""
    return or_(CompanyRule.status == DRAFT, and_(CompanyRule.status == MAKING, CompanyRule.updated_at >= _making_deadline()))


def _hit(rule_id):
    """이 규칙에 걸린 대조 결과 (SQL 조건)."""
    return RuleCheck.results.op("@>")(func.jsonb_build_array(func.jsonb_build_object("ruleId", rule_id, "hit", True)))


def rule_view(rule: CompanyRule) -> dict:
    return {
        "ruleId": rule.id,
        "status": status_of(rule),
        "code": rule_code(rule.number),
        "rule": rule.rule,
        "productCategory": rule.product_category,
        "phrases": rule.phrases,
        "lawRefs": rule.law_refs,
        "reason": rule.reason,
        "createdAt": to_kst(rule.created_at),
        "approvedAt": to_kst(rule.approved_at),
    }


def locked_rule(db: DbSession, rule_id: str, *allowed: str) -> CompanyRule:
    """규칙 행을 잠그고 최신 값으로 읽는다. 없거나 버린 초안이면 404, 허용한 상태가 아니면 409."""
    rule = db.get(CompanyRule, rule_id, with_for_update=True, populate_existing=True)
    if rule is None or rule.status == DROPPED:
        raise ApiError(404, "NOT_FOUND", "규칙을 찾을 수 없습니다.")
    if status_of(rule) not in allowed:
        raise ApiError(409, "STATE_CONFLICT", "다른 담당자가 먼저 처리했습니다. 최신 상태를 다시 조회해 주세요.")
    return rule


# ---------- 사례 ----------


def ad_texts(report: Report) -> list[str]:
    """AI가 짚은 문구. 없으면 문구 전체."""
    return [f["text"] for f in report.findings if f.get("text")] or [report.reviewed_text]


def law_refs(report: Report) -> list[str]:
    refs = [f"{s.get('title') or ''} {s.get('reference') or ''}".strip() for f in report.findings for s in f.get("sources") or []]
    return list(dict.fromkeys(r for r in refs if r))


def case_view(sub: LegalSubmission, review: Review, report: Report, reviewer: User | None) -> dict:
    return {
        "submissionId": sub.id,
        "title": review.title,
        "productCategory": review.product_category,
        "decision": report.decision,
        "reviewedText": report.reviewed_text,
        "adTexts": ad_texts(report),
        "opinion": sub.reason,
        "reviewer": user_ref(reviewer),
        "decidedAt": to_kst(sub.decided_at),
    }


def _case_rows():
    """의견을 보낸 법무 검토 건과 보고서·검토 건·담당자를 한 번에 읽는 쿼리."""
    return (
        select(LegalSubmission, Review, Report, User)
        .join(Review, Review.id == LegalSubmission.review_id)
        .join(Report, Report.run_id == LegalSubmission.report_run_id)
        .outerjoin(User, User.id == LegalSubmission.reviewer_id)
        .where(LegalSubmission.status == C.OPINION_SENT)
    )


@router.get("/cases", summary="사례 모아보기 (RC-1~5)",
            description="법무가 의견을 보낸 보고서, 최근 의견 순. q는 보고서 이름·문구·의견 포함 검색. "
            "linked: NONE(아직 규칙이 없는 사례)·LINKED(초안이나 규칙에 쓰였거나 규칙에 걸린 사례). days: 최근 N일(의견 전송일)")  # fmt: skip
def list_cases(
    user: Lawyer,
    q: Annotated[str, Query(max_length=100)] = "",
    category: Category | None = None,
    linked: Literal["NONE", "LINKED"] | None = None,
    days: Annotated[int | None, Query(ge=1, le=365)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: DbSession = Depends(get_db),
):
    # 초안·규칙의 근거가 된 사례이거나, 접수될 때 그 규칙에 걸렸던 보고서면 연결된 규칙으로 보여 준다
    source = select(CompanyRuleCase.rule_id).where(CompanyRuleCase.rule_id == CompanyRule.id, CompanyRuleCase.submission_id == LegalSubmission.id)
    checked = select(RuleCheck.submission_id).where(RuleCheck.submission_id == LegalSubmission.id, _hit(CompanyRule.id))
    uses = select(CompanyRule.id).where(
        or_(CompanyRule.status.in_((ACTIVE, OFF)), _is_open()),
        or_(source.correlate(CompanyRule, LegalSubmission).exists(), checked.correlate(CompanyRule, LegalSubmission).exists()),
    )  # fmt: skip
    item = func.json_build_object("ruleId", CompanyRule.id, "number", CompanyRule.number, "status", CompanyRule.status, "rule", CompanyRule.rule)
    rules = (
        uses.with_only_columns(func.coalesce(func.json_agg(aggregate_order_by(item, CompanyRule.id)), text("'[]'::json")))
        .correlate(LegalSubmission).scalar_subquery()
    )  # fmt: skip
    where = []
    if q.strip():
        needle = q.strip()
        where.append(or_(*(column.icontains(needle, autoescape=True) for column in (Review.title, Report.reviewed_text, LegalSubmission.reason))))
    if category:
        where.append(Review.product_category == category)
    if linked:
        used = uses.correlate(LegalSubmission).exists()
        where.append(used if linked == "LINKED" else ~used)
    if days:
        where.append(LegalSubmission.decided_at >= utcnow() - timedelta(days=days))
    # 건수를 같은 쿼리에서 세어 DB 왕복을 줄인다. 쪽을 넘겨 행이 없을 때만 total이 0이 된다
    rows = db.execute(
        _case_rows().add_columns(rules, func.count().over()).where(*where)
        .order_by(LegalSubmission.decided_at.desc(), LegalSubmission.id.desc()).limit(limit).offset(offset)
    ).all()  # fmt: skip
    return {
        "items": [
            {**case_view(*row[:4]), "rules": [{"ruleId": r["ruleId"], "code": rule_code(r["number"]), "status": r["status"], "rule": r["rule"]} for r in row[4]]}
            for row in rows
        ],
        "total": rows[0][5] if rows else 0,
    }


def _draft_case(sub: LegalSubmission, review: Review, report: Report) -> DraftCase:
    return DraftCase(review.title, review.product_category, review.main_ingredients or [], ad_texts(report), sub.reason or "", law_refs(report))


# ---------- 초안 만들기 (자동) ----------


def pick_similar(db: DbSession, submission_id: str) -> list[str]:
    """방금 의견을 보낸 건과 비슷한 사례. 그 건이 맨 앞이고, 2건이 안 되면 빈 목록.

    이미 초안이나 규칙에 쓴 사례(버린 초안 포함), 있는 규칙에 걸리는 사례, '문제없음' 의견은 쓰지 않는다.
    """
    taken = union_all(
        select(CompanyRuleCase.submission_id), select(RuleCheck.submission_id).where(RuleCheck.results.op("@>")(text("'[{\"hit\": true}]'::jsonb")))
    )
    rows = db.execute(
        _case_rows().where(LegalSubmission.id.not_in(taken))
        # 이번 건이 맨 앞, 나머지는 최근 의견부터
        .order_by((LegalSubmission.id == submission_id).desc(), LegalSubmission.decided_at.desc(), LegalSubmission.id.desc()).limit(POOL_MAX)
    ).all()  # fmt: skip
    if len(rows) < 2 or rows[0][0].id != submission_id:
        return []
    known = db.scalars(select(CompanyRule).where(CompanyRule.status.in_((DRAFT, ACTIVE, OFF)))).all()

    def usable(sub: LegalSubmission, review: Review, report: Report) -> bool:
        covered = any(r.product_category in (None, review.product_category) and find_phrases(report.reviewed_text, r.phrases) for r in known)
        return not covered and not is_fine(sub.reason or "")

    kept = [row[:3] for row in rows if usable(*row[:3])]
    if not kept or kept[0][0].id != submission_id:
        return []
    cases = [_draft_case(*row) for row in kept]
    return [submission_id, *(kept[i + 1][0].id for i in similar_to(cases[0], cases[1:], CASES_MAX - 1))]


def auto_draft(submission_id: str) -> None:
    """법무가 의견을 보낸 뒤 뒤에서 돈다. 비슷한 사례가 2건 이상이면 초안을 만든다. 실패해도 이미 보낸 의견에는 영향이 없다."""
    if not settings.openai_api_key:
        return
    try:
        with SessionLocal() as db:
            # 의견 두 개를 동시에 보내도 같은 사례로 초안이 두 개 생기지 않게 한 번에 하나씩 고른다
            db.execute(select(func.pg_advisory_xact_lock(func.hashtext("company_rules.auto_draft"))))
            ids = pick_similar(db, submission_id)
            if len(ids) < 2:
                return
            now = utcnow()
            rule = CompanyRule(id=new_id(db, "rule"), status=MAKING, attempt=1, phrases=[], law_refs=[], created_at=now, updated_at=now)
            db.add(rule)
            db.flush()
            db.add_all(CompanyRuleCase(rule_id=rule.id, submission_id=sid) for sid in ids)
            rule_id = rule.id
            db.commit()
    except Exception:
        logger.exception("사내 규칙 자동 초안 준비 실패 submissionId=%s", submission_id)
        return
    run_draft(rule_id, 1)


def run_draft(rule_id: str, attempt: int) -> None:
    """GPT를 기다리는 동안 DB 연결을 잡지 않으려고 읽기와 쓰기를 나눈다. 공통 이유가 없으면 초안을 지워 사례를 다음에 다시 쓸 수 있게 한다."""
    values: dict | None
    unused: list[str] = []
    try:
        with SessionLocal() as db:
            # 이번에 의견을 보낸 건(가장 최근)이 1번이 되게 한다
            rows = db.execute(
                _case_rows().join(CompanyRuleCase, CompanyRuleCase.submission_id == LegalSubmission.id).where(CompanyRuleCase.rule_id == rule_id)
                .order_by(LegalSubmission.decided_at.desc(), LegalSubmission.id.desc())
            ).all()  # fmt: skip
            ids, cases = [row[0].id for row in rows], [_draft_case(*row[:3]) for row in rows]
            latest_title = rows[0][1].title if rows else ""
        draft = make_draft(cases)
        unused = [sid for i, sid in enumerate(ids) if i not in draft.used]
        values = {
            "status": DRAFT, "rule": draft.rule, "product_category": draft.product_category, "phrases": draft.phrases,
            "law_refs": draft.law_refs, "reason": draft.reason, "error_code": None,
        }  # fmt: skip
    except NoCommonReason:
        values = None
    except DraftFailed as exc:
        logger.warning("사내 규칙 초안 실패 ruleId=%s code=%s", rule_id, exc.code)
        values = {"status": FAILED, "error_code": exc.code}
    except Exception as exc:  # noqa: BLE001 - 어떤 오류든 '만드는 중'에 멈추지 않게 실패로 남긴다
        logger.error("사내 규칙 초안 오류 ruleId=%s %s", rule_id, type(exc).__name__)
        values = {"status": FAILED, "error_code": "UNKNOWN"}
    with SessionLocal() as db:
        # 그사이 다시 만들었거나 버렸으면 늦게 온 결과는 쓰지 않는다
        rule = db.scalar(
            select(CompanyRule).where(CompanyRule.id == rule_id, CompanyRule.status == MAKING, CompanyRule.attempt == attempt).with_for_update()
        )
        if rule is None:
            return
        links = delete(CompanyRuleCase).where(CompanyRuleCase.rule_id == rule_id)
        if values is None:
            db.execute(links)
            db.delete(rule)
        else:
            if unused:
                db.execute(links.where(CompanyRuleCase.submission_id.in_(unused)))
            db.execute(update(CompanyRule).where(CompanyRule.id == rule_id).values(**values, updated_at=utcnow()))
            if values["status"] == DRAFT:
                # 승인은 법무팀 누구나 하므로 법무팀 전원에게 알린다. 누르면 이번에 의견을 보낸 건의 보고서가 열리고, 거기서 초안으로 간다
                for user_id in db.scalars(select(User.id).where(User.role == "LEGAL", User.status == "ACTIVE")):
                    notify(db, user_id, "RULE_DRAFT_READY", f"{latest_title} · 비슷한 의견이 모여 사내 규칙 초안이 만들어졌습니다.", submission_id=ids[0])
        db.commit()


@router.post("/rules/{ruleId}/retry", status_code=202, summary="[다시 만들기]", description="만들지 못한 초안만. 같은 사례를 다시 보낸다. 공통 이유가 없으면 초안이 사라진다(상세 404)")
def retry_draft(ruleId: str, tasks: BackgroundTasks, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    rule = locked_rule(db, ruleId, FAILED)
    rule.status, rule.error_code, rule.attempt, rule.updated_at = MAKING, None, rule.attempt + 1, utcnow()
    db.commit()
    tasks.add_task(run_draft, rule.id, rule.attempt)
    return rule_view(rule)


# ---------- 목록·상세 ----------


@router.get("/rules", summary="사내 규칙 탭 (RR-1·RR-9·RR-10)",
            description="drafts: 만드는 중(MAKING)·실패(FAILED)·승인 대기(DRAFT). rules: 사용 중(ACTIVE)·꺼짐(OFF), 번호가 큰 것부터. "
            "caseTitles는 근거 사례 이름, hitCount는 걸린 보고서 수")  # fmt: skip
def list_rules(user: Lawyer, db: DbSession = Depends(get_db)):
    titles = (
        select(func.coalesce(func.json_agg(aggregate_order_by(Review.title, LegalSubmission.id)), text("'[]'::json")))
        .select_from(CompanyRuleCase)
        .join(LegalSubmission, LegalSubmission.id == CompanyRuleCase.submission_id)
        .join(Review, Review.id == LegalSubmission.review_id)
        .where(CompanyRuleCase.rule_id == CompanyRule.id).scalar_subquery()
    )  # fmt: skip
    hits = select(func.count()).select_from(RuleCheck).where(_hit(CompanyRule.id)).correlate(CompanyRule).scalar_subquery()
    rows = db.execute(
        select(CompanyRule, titles, hits).where(CompanyRule.status != DROPPED).order_by(CompanyRule.number.desc(), CompanyRule.created_at.desc())
    ).all()
    items = [{**rule_view(rule), "caseTitles": case_titles, "hitCount": count} for rule, case_titles, count in rows]
    return {
        "drafts": [i for i in items if i["status"] in (MAKING, FAILED, DRAFT)],
        "rules": [i for i in items if i["status"] in (ACTIVE, OFF)],
    }


@router.get("/rules-in-use", summary="사용 중인 사내 규칙 (마케팅·법무 읽기 전용)",
            description="법무가 승인해 켜 둔 규칙(ACTIVE)만, 번호 순. 근거 사례·걸린 보고서·초안은 법무 전용이라 넣지 않는다 (12/23 팀 결정)")  # fmt: skip
def list_rules_in_use(user: Staff, db: DbSession = Depends(get_db)):
    rows = db.scalars(select(CompanyRule).where(CompanyRule.status == ACTIVE).order_by(CompanyRule.number)).all()
    fields = ("ruleId", "code", "rule", "productCategory", "phrases", "lawRefs", "reason", "approvedAt")
    return {"rules": [{key: view[key] for key in fields} for view in map(rule_view, rows)]}


HITS_SHOWN = 20


@router.get("/rules/{ruleId}", summary="초안·규칙 상세 (RR-2·RR-8), 보고서의 [이전 사례 보기]",
            description="cases: 초안을 만든 근거 사례. hits: 이 규칙에 걸린 보고서 최근 20건(total은 전체). 의견을 보낸 건이면 opinion이 있다")  # fmt: skip
def get_rule(ruleId: str, user: Lawyer, db: DbSession = Depends(get_db)):
    approver = aliased(User)
    found = db.execute(
        select(CompanyRule, approver).outerjoin(approver, approver.id == CompanyRule.approved_by)
        .where(CompanyRule.id == ruleId, CompanyRule.status != DROPPED)
    ).first()  # fmt: skip
    if found is None:
        raise ApiError(404, "NOT_FOUND", "규칙을 찾을 수 없습니다.")
    rule, approved_by = found
    cases = db.execute(
        _case_rows().join(CompanyRuleCase, CompanyRuleCase.submission_id == LegalSubmission.id)
        .where(CompanyRuleCase.rule_id == ruleId).order_by(LegalSubmission.decided_at.desc(), LegalSubmission.id.desc())
    ).all()  # fmt: skip
    hits = db.execute(
        select(LegalSubmission, Review.title, RuleCheck.results, func.count().over())
        .join(RuleCheck, RuleCheck.submission_id == LegalSubmission.id)
        .join(Review, Review.id == LegalSubmission.review_id)
        .where(_hit(ruleId)).order_by(LegalSubmission.sent_at.desc(), LegalSubmission.id.desc()).limit(HITS_SHOWN)
    ).all() if rule.number else []  # fmt: skip
    return {
        **rule_view(rule),
        "approvedBy": user_ref(approved_by),
        "cases": [case_view(*row) for row in cases],
        "hits": {
            "total": hits[0][3] if hits else 0,
            "items": [{
                "submissionId": sub.id,
                "title": title,
                "matchedTexts": [m["text"] for r in results if r["ruleId"] == ruleId for m in r["matches"]],
                "legalStatus": sub.status,
                "opinion": sub.reason,
                "sentAt": to_kst(sub.sent_at),
                "decidedAt": to_kst(sub.decided_at),
            } for sub, title, results, _ in hits],
        },
    }  # fmt: skip


# ---------- 승인·고치기·버리기·켜고 끄기 ----------


def _apply(rule: CompanyRule, body: RuleBody) -> None:
    rule.rule, rule.product_category = body.rule, body.product_category
    rule.phrases, rule.law_refs = body.phrases, list(dict.fromkeys(body.law_refs))
    rule.updated_at = utcnow()


@router.post("/rules/{ruleId}/approve", summary="[승인]·[고친 내용으로 승인] (RR-3·RR-5)",
             description="승인 대기 초안만(아니면 409). 화면에 보이는 내용을 그대로 보낸다. R-번호가 붙고 다음에 접수되는 적합 보고서부터 대조한다")  # fmt: skip
def approve_rule(ruleId: str, body: RuleBody, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    rule = locked_rule(db, ruleId, DRAFT)
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext("company_rules.number"))))  # 동시에 승인해도 번호가 겹치지 않게
    _apply(rule, body)
    rule.number = (db.scalar(select(func.max(CompanyRule.number))) or 0) + 1
    rule.status, rule.approved_by, rule.approved_at = ACTIVE, user.id, rule.updated_at
    db.commit()
    return rule_view(rule)


@router.patch("/rules/{ruleId}", summary="승인된 규칙 [고치기]", description="사용 중이거나 꺼진 규칙만. 이미 대조한 보고서의 결과는 바뀌지 않는다")
def edit_rule(ruleId: str, body: RuleBody, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    rule = locked_rule(db, ruleId, ACTIVE, OFF)
    _apply(rule, body)
    db.commit()
    return rule_view(rule)


@router.post("/rules/{ruleId}/drop", status_code=204, summary="초안 [버리기] (RR-4)", description="승인 대기나 실패한 초안만. 사례는 그대로 남지만 그 사례로는 초안을 다시 만들지 않는다")
def drop_draft(ruleId: str, body: DropRequest, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    rule = locked_rule(db, ruleId, DRAFT, FAILED)
    rule.status, rule.drop_reason, rule.updated_at = DROPPED, body.reason, utcnow()
    db.commit()


@router.post("/rules/{ruleId}/enabled", summary="규칙 켜고 끄기 (RR-6·RR-7)", description="끄면 다음에 접수되는 보고서부터 대조하지 않는다")
def set_enabled(ruleId: str, body: EnabledRequest, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    rule = locked_rule(db, ruleId, ACTIVE, OFF)
    rule.status, rule.updated_at = ACTIVE if body.enabled else OFF, utcnow()
    db.commit()
    return rule_view(rule)
