"""법무 담당자 API. 설계서 3장 '업무 상태'·5장 '법무팀 검토함'·6장.

GET  /legal-submissions/{submissionId}          검토 보고서 (LG-12·LG-20·LG-21). 상태를 바꾸지 않는다
POST /legal-submissions/{submissionId}/start    [검토 시작] → 담당자 지정 (PENDING → IN_REVIEW)
POST /legal-submissions/{submissionId}/opinion  검토 의견 [전송] (IN_REVIEW → OPINION_SENT)
POST /legal-submissions/{submissionId}/rule-check  사내 규칙 [다시 확인] (대조 기록이 없거나 실패한 건만)

법무 상태: 검토 대기(PENDING) → 검토 중(IN_REVIEW) → 검토 의견 전송(OPINION_SENT).
먼저 [검토 시작]을 누른 사람만 담당자가 되고, 담당자만 의견을 보낸다. 다른 법무 담당자는 읽기만 한다.

잠금 순서 (설계서 3장): users → reviews → legal_submissions. 상태를 바꾸면 reviews.updated_at도 바뀌므로
법무 요청 행보다 검토 건 행을 먼저 잠근다. 담당 건 이관(reviews → legal_submissions)과 순서가 같아야 교착이 없다.
"""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import Field
from sqlalchemy import and_, func, select, text
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import aliased

from app.core.activity import log_activity
from app.core.deps import Lawyer, get_db, lock_actor
from app.core.errors import ApiError
from app.core.idempotency import IdemKey, run_idempotent
from app.core.schemas import CamelModel, Text
from app.core.security import utcnow
from app.core.times import to_kst
from app.library.rule_check import DONE, rule_check_view, rule_code, save_rule_check
from app.library.rules import auto_draft
from app.models import Attachment, CompanyRule, CompanyRuleCase, LegalSubmission, Report, Review, ReviewAttachment, ReviewRun, RuleCheck, User
from app.notifications.service import notify
from app.reviews import codes as C
from app.reviews.facts import evidence_view, text_hash
from app.reviews.state import report_view, user_ref

router = APIRouter(prefix="/legal-submissions")


OPINION_MAX = 1000  # 법무 검토 의견. 넘으면 잘라내지 않고 422


class FactEvidence(CamelModel):
    """등록 정보와 일치하는 말 하나와, 법무가 무엇으로 확인했는지 남기는 이력. 적은 글의 진위는 시스템이 확인하지 않는다."""

    text: Annotated[Text, Field(max_length=200)]
    evidence: Annotated[Text, Field(min_length=2, max_length=200)]


class OpinionRequest(CamelModel):
    reason: Annotated[Text, Field(max_length=OPINION_MAX)]  # 검토 의견 (필수). 적합·부적합 값은 보내지 않는다
    fact_evidence: list[FactEvidence] = Field(default_factory=list, max_length=60)  # 증빙을 확인한 말. 모두 확인해야 게시할 수 있다


def confirm_facts(db: DbSession, sub: LegalSubmission, user: User, given: list[FactEvidence], now) -> None:
    """증빙 확인을 이 요청이 가리키는 보고서의 실행에 남긴다. 보고서 버전과 문구 해시를 함께 적어 다른 문구에 쓰이지 않게 한다."""
    if not given:
        return
    report = db.get(Report, sub.report_run_id)
    run = db.get(ReviewRun, sub.report_run_id)
    check = (run.suggest_request or {}).get("factCheck") or {}
    known = {item["text"] for item in check.get("open") or []}
    if not known or check.get("textHash") != text_hash(report.reviewed_text):
        raise ApiError(409, "STATE_CONFLICT", "이 보고서에는 증빙으로 확인할 내용이 없습니다. 최신 상태를 다시 조회해 주세요.")
    if any(item.text not in known for item in given):
        raise ApiError(422, "VALIDATION_ERROR", "이 보고서의 확인 목록에 없는 내용입니다.", field_errors=[{"field": "factEvidence", "code": "INVALID"}])
    run.suggest_request = {**run.suggest_request, "factCheck": {**check, "confirmation": {
        "by": user.id, "at": now.isoformat(), "submissionId": sub.id, "reportRunId": report.run_id, "reportVersion": report.version,
        "textHash": check["textHash"], "items": [item.model_dump() for item in given]}}}


def get_submission_or_404(db: DbSession, submission_id: str, *, lock: bool = False) -> LegalSubmission:
    sub = db.get(LegalSubmission, submission_id, with_for_update=lock or None, populate_existing=lock)
    if sub is None:
        raise ApiError(404, "NOT_FOUND", "보고서를 찾을 수 없습니다.")
    return sub


def lock_review_then_submission(db: DbSession, submission_id: str) -> LegalSubmission:
    """잠금 순서대로 검토 건 행을 먼저 잠그고, 그다음 법무 요청 행을 잠가 최신 값으로 읽는다. 없으면 404."""
    sub = get_submission_or_404(db, submission_id)
    db.get(Review, sub.review_id, with_for_update=True)
    return get_submission_or_404(db, submission_id, lock=True)


def detail_actions(sub: LegalSubmission, user: User) -> list[str]:
    """상세 화면 버튼. 배정된 담당자이고 검토 중이면 [전송]만. 그 외(다른 담당자·검토 대기·전송 완료)는 빈 배열."""
    if sub.status == C.IN_REVIEW and sub.reviewer_id == user.id:
        return [C.SEND_OPINION]
    return []


def assignment_view(db: DbSession, sub: LegalSubmission, user: User) -> dict:
    """[검토 시작] 응답: 현재 법무 상태·담당자·지정 시각·버튼."""
    return {
        "submissionId": sub.id,
        "legalStatus": sub.status,
        "reviewer": user_ref(db.get(User, sub.reviewer_id)) if sub.reviewer_id else None,
        "startedAt": to_kst(sub.started_at),
        "allowedActions": detail_actions(sub, user),
    }


def _attachments_json(review_id_column):
    """검토 건의 첨부 목록을 JSON 배열 하나로 (본 쿼리에 끼워 넣어 DB 왕복을 줄인다). 순서는 review_attachment_list와 같다."""
    item = func.json_build_object("attachmentId", Attachment.id, "filename", Attachment.filename, "size", Attachment.size)
    return (
        select(func.coalesce(func.json_agg(aggregate_order_by(item, Attachment.created_at, Attachment.id)), text("'[]'::json")))
        .select_from(Attachment)
        .join(ReviewAttachment, ReviewAttachment.attachment_id == Attachment.id)
        .where(ReviewAttachment.review_id == review_id_column)
        .scalar_subquery()
    )


def _rule_draft_json(submission_id_column):
    """이 건으로 만든 사내 규칙 초안·규칙 (버린 것 제외) {ruleId, number, status}. 없으면 null. 본 쿼리에 끼워 넣는다."""
    item = func.json_build_object("ruleId", CompanyRule.id, "number", CompanyRule.number, "status", CompanyRule.status)
    return (
        select(item).select_from(CompanyRule)
        .join(CompanyRuleCase, CompanyRuleCase.rule_id == CompanyRule.id)
        .where(CompanyRuleCase.submission_id == submission_id_column, CompanyRule.status != "DROPPED")
        .limit(1).scalar_subquery()
    )  # fmt: skip


def submission_detail(db: DbSession, submission_id: str, user: User) -> dict:
    """GET /legal-submissions/{submissionId} 응답 (설계서 6장 '법무 검토 보고서 응답'). 보고서는 요청 시점에 고정된 것.

    DB가 멀어 왕복 1번이 약 0.17초라, 요청·검토 건·보고서·직전 버전·보낸 사람·담당자·첨부를 쿼리 한 번으로 읽는다. 없으면 404.
    """
    sender, reviewer, prev = aliased(User), aliased(User), aliased(Report)
    found = db.execute(
        select(LegalSubmission, Review, Report, prev, sender, reviewer, _attachments_json(Review.id), RuleCheck, _rule_draft_json(LegalSubmission.id),
               ReviewRun.suggest_request["factCheck"])
        .join(Review, Review.id == LegalSubmission.review_id)
        .join(Report, Report.run_id == LegalSubmission.report_run_id)
        .join(ReviewRun, ReviewRun.id == Report.run_id)
        # 직전 버전의 번호·판정·문구만 준다 (설계서 마케팅 previousReport와 같은 모양, 화면의 '이전 문구'). v1이면 null
        .outerjoin(prev, and_(prev.review_id == Review.id, prev.version == Report.version - 1))
        .outerjoin(sender, sender.id == LegalSubmission.sender_id)
        .outerjoin(reviewer, reviewer.id == LegalSubmission.reviewer_id)
        .outerjoin(RuleCheck, RuleCheck.submission_id == LegalSubmission.id)
        .where(LegalSubmission.id == submission_id)
    ).first()
    if found is None:
        raise ApiError(404, "NOT_FOUND", "보고서를 찾을 수 없습니다.")
    sub, review, report, prev_report, sender_user, reviewer_user, attachments, rule_check, linked, fact_check = found
    rule_draft = {"ruleId": linked["ruleId"], "code": rule_code(linked["number"]), "status": linked["status"]} if linked else None
    previous = {"version": prev_report.version, "decision": prev_report.decision, "reviewedText": prev_report.reviewed_text} if prev_report else None
    return {
        "submissionId": sub.id,
        "reviewId": review.id,
        "title": review.title,
        "productCategory": review.product_category,
        "channel": review.channel,
        "mainIngredients": review.main_ingredients or [],
        "recognitionNo": review.recognition_no,
        "netWeight": review.net_weight,  # 실제 내용량. 광고 문구와 비교할 때 쓴다. 없으면 null
        "shelfLife": review.shelf_life,  # 실제 소비기한. 없으면 null
        "text": report.reviewed_text,  # 요청 시점의 광고 문구 (재심의 보고서면 AI 추천 문구)
        "attachments": attachments,
        "sender": user_ref(sender_user),
        "sentAt": to_kst(sub.sent_at),
        "reportRunId": sub.report_run_id,
        "stage": report.stage,
        "decision": report.decision,
        "report": report_view(report),
        "previousReport": previous,
        "ruleCheck": rule_check_view(rule_check),  # 사내 규칙 대조 결과. 법무 응답에만 있다. 대조한 적이 없으면 null
        "ruleDraft": rule_draft,  # 이 건으로 만든 사내 규칙 초안·규칙 {ruleId, code, status}. 없으면 null
        "factEvidence": evidence_view(fact_check),  # 증빙으로 확인할 말과 확인 기록. 없으면 null
        "legalStatus": sub.status,
        "reviewer": user_ref(reviewer_user),
        "startedAt": to_kst(sub.started_at),
        "decidedAt": to_kst(sub.decided_at),
        "reason": sub.reason,
        "allowedActions": detail_actions(sub, user),
    }


@router.get(
    "/{submissionId}",
    summary="법무 검토 보고서 (LG-12·LG-20·LG-21)",
    description="법무 담당자만. 요청 시점에 고정된 보고서와 법무 상태·검토 의견. 상태를 바꾸지 않는다. "
    "previousReport는 그 보고서 직전 버전의 {version, decision, reviewedText}(v1이면 null). "
    "조회할 때마다 활동 로그 REPORT_VIEWED. 배정된 담당자이고 검토 중이면 allowedActions=[SEND_OPINION]",
)
def get_submission(submissionId: str, user: Lawyer, db: DbSession = Depends(get_db)):
    result = submission_detail(db, submissionId, user)
    log_activity(db, user.id, "REPORT_VIEWED", f"{result['title']} 검토 보고서")
    db.commit()
    return result


@router.post(
    "/{submissionId}/start",
    summary="[검토 시작] → 담당자 지정 (PENDING → IN_REVIEW)",
    description="검토 대기 건이면 누른 사람을 담당자로 지정한다. 여러 명이 동시에 눌러도 첫 지정만 기록한다. "
    "이미 지정됐거나 의견을 보낸 건이면 바꾸지 않고 200과 현재 상태를 준다(다른 담당자면 allowedActions=[]로 읽기 전용)",
)
def start_review(submissionId: str, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    sub = lock_review_then_submission(db, submissionId)  # 동시에 눌러도 한 명만 지정되도록 잠근다 (검토 건 → 법무 요청)
    if sub.status == C.PENDING:
        now = utcnow()
        sub.status, sub.reviewer_id, sub.started_at = C.IN_REVIEW, user.id, now
        review = db.get(Review, sub.review_id)
        review.updated_at = now
    result = assignment_view(db, sub, user)
    db.commit()
    return result


@router.post(
    "/{submissionId}/rule-check",
    summary="사내 규칙 [다시 확인] (RP-6)",
    description="대조 기록이 없거나(기능이 생기기 전 접수) 실패한 건만 지금 사용 중인 규칙으로 대조한다. 이미 대조한 건은 저장된 결과를 그대로 준다",
)
def recheck_rules(submissionId: str, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    get_submission_or_404(db, submissionId, lock=True)
    check = db.get(RuleCheck, submissionId)
    if check is None or check.status != DONE:
        check = save_rule_check(db, submissionId)
    result = rule_check_view(check)
    db.commit()
    return result


@router.post(
    "/{submissionId}/opinion",
    summary="검토 의견 [전송] (LG-13·LG-18)",
    description="reason(검토 의견) 필수, 비어 있으면 422. 지정된 담당자만(아니면 403), 검토 중일 때만(아니면 409 STATE_CONFLICT). "
    "성공하면 legalStatus=OPINION_SENT, decidedAt을 주고 요청한 마케팅 담당자에게 알린다. "
    "응답한 뒤 뒤에서 비슷한 사례를 찾아 2건 이상이면 사내 규칙 초안을 만든다(가린 내용이 OpenAI로 나간다)",
)
def send_opinion(
    submissionId: str,
    body: OpinionRequest,
    tasks: BackgroundTasks,
    user: Lawyer,
    db: DbSession = Depends(get_db),
    idempotency_key: IdemKey = None,
):
    def work():
        lock_actor(db, user, "LEGAL")
        sub = lock_review_then_submission(db, submissionId)  # 검토 건 → 법무 요청 순서로 잠근다
        if sub.status != C.IN_REVIEW:
            raise ApiError(409, "STATE_CONFLICT", "검토 중인 건에만 의견을 보낼 수 있습니다. 최신 상태를 다시 조회해 주세요.")
        if sub.reviewer_id != user.id:
            raise ApiError(403, "FORBIDDEN", "담당자로 지정된 사람만 검토 의견을 보낼 수 있습니다.")
        now = utcnow()
        sub.status, sub.reason, sub.decided_at = C.OPINION_SENT, body.reason, now
        confirm_facts(db, sub, user, body.fact_evidence, now)
        review = db.get(Review, sub.review_id)
        review.updated_at = now
        # 담당 건 이관 때 sender_id도 받는 사람으로 바뀌므로, 지금 담당하는 마케팅 담당자에게 간다
        if sub.sender_id:
            notify(
                db, sub.sender_id, "LEGAL_OPINION_SENT", f"[{review.title}] 법무팀 검토 의견이 도착했습니다.",
                review_id=review.id, submission_id=sub.id, menu="SENT_LIST",
            )  # fmt: skip
        log_activity(db, user.id, "LEGAL_OPINION_SENT", review.title)
        return 200, {
            "submissionId": sub.id,
            "legalStatus": sub.status,
            "reviewer": user_ref(user),
            "decidedAt": to_kst(sub.decided_at),
            "reason": sub.reason,
            "allowedActions": detail_actions(sub, user),
        }

    payload = {"submissionId": submissionId, **body.model_dump(by_alias=True, exclude_defaults=True)}
    response = run_idempotent(db, user.id, idempotency_key, payload, work)
    tasks.add_task(auto_draft, submissionId)  # 같은 요청이 다시 와도 이미 쓴 사례는 건너뛴다
    return response
