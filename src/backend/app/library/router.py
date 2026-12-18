"""자료실 API (법무 담당자만). 시안 LR-1~45.

법령 원문
GET   /library/laws?q=&kind=&limit=                 법령 원문 검색 (LR-1~4)
GET   /library/laws/{provisionId}                   원문 팝업: 같은 조·별표 전체와 목차 (LR-5)

사례 모아보기
GET   /library/cases?q=                             아직 묶지 않은 "법무 검토 필요" 건 (LR-12~24)
GET   /library/bundles?q=&status=                   사례 묶음 목록
POST  /library/bundles                              새 묶음 만들기 (LR-16~18)
GET   /library/bundles/{bundleId}                   묶음 열기 / 규칙 상세 (LR-25, LR-38)
PATCH /library/bundles/{bundleId}                   [임시 저장] (LR-32)
POST  /library/bundles/{bundleId}/cases             [기존 묶음에 넣기]·[사례 더 넣기] (LR-19, LR-28)
DELETE /library/bundles/{bundleId}/cases/{subId}    사례 [빼기] (LR-30)
POST  /library/bundles/{bundleId}/provisions        [사례 묶음에 근거로 추가] (LR-7~10)
POST  /library/bundles/{bundleId}/register          [규칙으로 등록] (LR-34~37)

사내 검토 규칙
GET   /library/rules                                규칙 목록 (LR-36)
PATCH /library/rules/{bundleId}                     AI 학습 자료 넣기·빼기 (LR-39~41)
GET   /library/rules/training.xlsx                  학습 자료 내려받기 (LR-42~44)

사례 = "법무 검토 필요" 표시가 있는 보고서로 법무에 넘어온 검토 요청(legal_submissions) 1건. 한 건은 한 묶음에만 들어간다.
묶음은 [규칙으로 등록]하면 규칙이 되고, 그 뒤로는 지우거나 고치지 않는다 (학습 자료 포함 여부만 바꾼다).
잠금 순서: users → case_bundles.
"""

import io
from datetime import datetime
from typing import Annotated, Literal

import xlsxwriter
from fastapi import APIRouter, Depends, Query, Response
from pydantic import Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from app.core.deps import Lawyer, get_db, lock_actor
from app.core.errors import ApiError
from app.core.ids import new_id
from app.core.schemas import CamelModel, Text
from app.core.security import utcnow
from app.core.times import KST, to_kst
from app.library.laws import search_provisions
from app.models import BundleCase, BundleEvent, CaseBundle, LawProvision, LegalSubmission, Report, Review, User
from app.reviews.state import user_ref

router = APIRouter(prefix="/library")

DRAFTING, REGISTERED = "DRAFTING", "REGISTERED"
RESULT_LABEL = {"NEEDS_FIX": "보완 필요", "UNSUITABLE": "부적합"}
KIND_LABEL = {"LAW": "법률", "DECREE": "시행령", "RULE": "시행규칙", "NOTICE": "고시"}
MAX_PROVISIONS = 10

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
SubmissionIds = Annotated[list[str], Field(min_length=1, max_length=100)]


def rule_title(b: CaseBundle) -> str:
    """규칙 목록 제목·확인창 문장. 시안 그대로 조사는 은(는)·(으)로를 쓴다."""
    return f"‘{b.expression}’은(는) {b.meaning}(으)로 봅니다" if b.expression and b.meaning else f"‘{b.name}’ 사례 묶음"


def interpretation(b: CaseBundle) -> str | None:
    return f"‘{b.expression}’은(는) {b.meaning}(으)로 해석될 필요가 있다." if b.expression and b.meaning else None


def get_bundle_or_404(db: DbSession, bundle_id: str, *, lock: bool = False) -> CaseBundle:
    b = db.get(CaseBundle, bundle_id, with_for_update=lock or None, populate_existing=lock)
    if b is None:
        raise ApiError(404, "NOT_FOUND", "사례 묶음을 찾을 수 없습니다.")
    return b


def require_drafting(b: CaseBundle) -> None:
    if b.status != DRAFTING:
        raise ApiError(409, "STATE_CONFLICT", "규칙으로 등록된 묶음은 바꿀 수 없습니다.")


def add_event(db: DbSession, bundle_id: str, actor_id: str, action: str, detail: str | None = None) -> None:
    db.add(BundleEvent(id=new_id(db, "bev"), bundle_id=bundle_id, actor_id=actor_id, action=action,
                       detail=detail, occurred_at=utcnow()))  # fmt: skip


def flagged_submissions(db: DbSession):
    """사례가 될 수 있는 건: 법무로 넘어온 보고서에 "법무 검토 필요" 표시가 1개 이상."""
    return (
        select(LegalSubmission, Report, Review)
        .join(Report, Report.run_id == LegalSubmission.report_run_id)
        .join(Review, Review.id == LegalSubmission.review_id)
        .where(func.jsonb_array_length(Report.legal_check_flags) > 0)
    )


def case_view(sub: LegalSubmission, report: Report, review: Review) -> dict:
    return {
        "submissionId": sub.id,
        "title": review.title,
        "text": report.reviewed_text,
        "productCategory": review.product_category,
        "sentAt": to_kst(sub.sent_at),
        "flagMessages": [f.get("message") for f in report.legal_check_flags if f.get("message")],
    }


def take_cases(db: DbSession, bundle: CaseBundle, submission_ids: list[str], now: datetime) -> int:
    """아직 묶지 않은 "법무 검토 필요" 건을 묶음에 넣는다. 하나라도 안 되면 아무것도 넣지 않는다."""
    ids = list(dict.fromkeys(submission_ids))
    found = {s.id for s, _, _ in db.execute(flagged_submissions(db).where(LegalSubmission.id.in_(ids))).all()}
    if missing := [i for i in ids if i not in found]:
        raise ApiError(404, "NOT_FOUND", "사례로 넣을 수 없는 건이 있습니다. 목록을 새로고침해 주세요.", details={"submissionIds": missing})
    taken = db.scalars(select(BundleCase.submission_id).where(BundleCase.submission_id.in_(ids))).all()
    if taken:
        raise ApiError(409, "ALREADY_BUNDLED", "이미 다른 묶음에 들어간 건이 있습니다. 목록을 새로고침해 주세요.",
                       details={"submissionIds": list(taken)})  # fmt: skip
    for sid in ids:
        db.add(BundleCase(submission_id=sid, bundle_id=bundle.id, added_at=now))
    try:
        db.flush()
    except IntegrityError:  # 다른 사람이 같은 건을 동시에 묶은 경우
        db.rollback()
        raise ApiError(409, "ALREADY_BUNDLED", "이미 다른 묶음에 들어간 건이 있습니다. 목록을 새로고침해 주세요.")
    bundle.updated_at = now
    return len(ids)


def provision_snapshot(db: DbSession, bundle: CaseBundle, provision_ids: list[str]) -> list[dict]:
    """근거 조문을 고른 때의 내용으로 저장한다. 이미 저장된 조문은 법령 사본이 바뀌어도 그대로 둔다."""
    ids = list(dict.fromkeys(provision_ids))
    if len(ids) > MAX_PROVISIONS:
        raise ApiError(422, "VALIDATION_ERROR", f"근거 조문은 {MAX_PROVISIONS}개까지 넣을 수 있습니다.",
                       field_errors=[{"field": "provisionIds", "code": "TOO_MANY"}])  # fmt: skip
    kept = {p["provisionId"]: p for p in bundle.provisions}
    rows = {p.id: p for p in db.scalars(select(LawProvision).where(LawProvision.id.in_([i for i in ids if i not in kept])))}
    out = []
    for pid in ids:
        if pid in kept:
            out.append(kept[pid])
        elif (p := rows.get(pid)) is not None:
            out.append({"provisionId": p.id, "docTitle": p.doc_title, "docKind": p.doc_kind, "ref": p.ref, "text": p.text})
        else:
            raise ApiError(422, "VALIDATION_ERROR", "찾을 수 없는 근거 조문이 있습니다. 법령 원문에서 다시 골라 주세요.",
                           field_errors=[{"field": "provisionIds", "code": "NOT_FOUND"}])  # fmt: skip
    return out


def case_counts(db: DbSession, bundle_ids: list[str]) -> dict[str, int]:
    if not bundle_ids:
        return {}
    rows = db.execute(
        select(BundleCase.bundle_id, func.count()).where(BundleCase.bundle_id.in_(bundle_ids)).group_by(BundleCase.bundle_id)
    ).all()
    return dict(rows)


def users_by_id(db: DbSession, ids: set[str | None]) -> dict[str, User]:
    ids = {i for i in ids if i}
    return {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


def bundle_summary(b: CaseBundle, count: int, users: dict[str, User]) -> dict:
    return {
        "bundleId": b.id,
        "name": b.name,
        "note": b.note,
        "status": b.status,
        "caseCount": count,
        "title": rule_title(b),
        "result": b.result,
        "provisions": [{"provisionId": p["provisionId"], "docTitle": p["docTitle"], "ref": p["ref"]} for p in b.provisions],
        "inTraining": b.in_training,
        "createdBy": user_ref(users.get(b.created_by)),
        "createdAt": to_kst(b.created_at),
        "registeredBy": user_ref(users.get(b.registered_by)),
        "registeredAt": to_kst(b.registered_at),
    }


def bundle_detail(db: DbSession, b: CaseBundle) -> dict:
    cases = db.execute(
        flagged_submissions(db).join(BundleCase, BundleCase.submission_id == LegalSubmission.id)
        .where(BundleCase.bundle_id == b.id).order_by(LegalSubmission.sent_at.desc(), LegalSubmission.id)
    ).all()  # fmt: skip
    events = db.scalars(select(BundleEvent).where(BundleEvent.bundle_id == b.id).order_by(BundleEvent.occurred_at.desc(), BundleEvent.id.desc())).all()
    users = users_by_id(db, {b.created_by, b.registered_by, *(e.actor_id for e in events)})
    return {
        **bundle_summary(b, len(cases), users),
        "expression": b.expression,
        "meaning": b.meaning,
        "reason": b.reason,
        "interpretation": interpretation(b),
        "provisions": b.provisions,
        "cases": [case_view(*row) for row in cases],
        "events": [
            {"action": e.action, "detail": e.detail, "actor": user_ref(users.get(e.actor_id)), "occurredAt": to_kst(e.occurred_at)}
            for e in events
        ],
    }


# ---------- 법령 원문 ----------


def rules_by_provision(db: DbSession) -> dict[str, list[dict]]:
    """조문 ID → 이 조문을 근거로 쓴 묶음·규칙 (검색 결과의 '사내 규칙 있음', 원문 팝업의 '사내 검토 규칙')."""
    out: dict[str, list[dict]] = {}
    for b in db.scalars(select(CaseBundle).where(func.jsonb_array_length(CaseBundle.provisions) > 0)):
        for p in b.provisions:
            out.setdefault(p["provisionId"], []).append({"bundleId": b.id, "title": rule_title(b), "status": b.status})
    return out


def provision_view(p: LawProvision, rules: dict[str, list[dict]]) -> dict:
    return {
        "provisionId": p.id,
        "documentId": p.document_id,
        "docTitle": p.doc_title,
        "docKind": p.doc_kind,
        "ref": p.ref,
        "heading": p.heading,
        "text": p.text,
        "depth": p.depth,
        "rules": rules.get(p.id, []),
    }


@router.get("/laws", summary="법령 원문 검색 (LR-1~4)",
            description="띄어쓰기로 나눈 낱말이 모두 들어간 현행 조문(법령 이름·조문 번호·본문). 조문 번호·제목에 들어 있으면 앞에 온다. "
            "kind: LAW(법률)·DECREE(시행령)·RULE(시행규칙)·NOTICE(고시). total은 전체 건수, items는 limit건까지")  # fmt: skip
def search_laws(
    user: Lawyer,
    q: Annotated[str, Query(min_length=1, max_length=100)],
    kind: Literal["LAW", "DECREE", "RULE", "NOTICE"] | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    db: DbSession = Depends(get_db),
):
    if not q.strip():
        raise ApiError(422, "VALIDATION_ERROR", "검색어를 입력해 주세요.", field_errors=[{"field": "q", "code": "REQUIRED"}])
    rows, total = search_provisions(db, q, kind, limit)
    rules = rules_by_provision(db)
    return {"items": [provision_view(p, rules) for p in rows], "total": total}


@router.get("/laws/{provisionId}", summary="법령 원문 팝업 (LR-5)",
            description="고른 조문이 든 조·별표 전체(group)와 그 법령의 목차(toc: 조·별표 첫 줄). 목차를 누르면 그 항목 ID로 다시 부른다")  # fmt: skip
def get_law(provisionId: str, user: Lawyer, db: DbSession = Depends(get_db)):
    p = db.get(LawProvision, provisionId)
    if p is None:
        raise ApiError(404, "NOT_FOUND", "조문을 찾을 수 없습니다. 법령 사본이 새로 들어왔을 수 있으니 다시 검색해 주세요.")
    rules = rules_by_provision(db)
    group = db.scalars(
        select(LawProvision).where(LawProvision.document_id == p.document_id, LawProvision.group_id == p.group_id).order_by(LawProvision.seq)
    ).all()
    if len(group) <= 1 and not p.ref:  # 번호 없는 고시 문단은 앞뒤 문단을 함께 보여 준다
        group = db.scalars(
            select(LawProvision).where(LawProvision.document_id == p.document_id, LawProvision.seq.between(p.seq - 5, p.seq + 10))
            .order_by(LawProvision.seq)
        ).all()  # fmt: skip
    # 목차: 그룹마다 첫 줄 하나 (조·별표 단위)
    firsts = (
        select(LawProvision.group_id, func.min(LawProvision.seq).label("seq"))
        .where(LawProvision.document_id == p.document_id, LawProvision.ref != "")
        .group_by(LawProvision.group_id).subquery()
    )  # fmt: skip
    toc = db.execute(
        select(LawProvision.id, LawProvision.ref, LawProvision.heading)
        .join(firsts, (LawProvision.group_id == firsts.c.group_id) & (LawProvision.seq == firsts.c.seq))
        .where(LawProvision.document_id == p.document_id).order_by(LawProvision.seq).limit(400)
    ).all()  # fmt: skip
    return {
        "provision": provision_view(p, rules),
        "group": [provision_view(g, rules) for g in group],
        "toc": [{"provisionId": i, "ref": r, "heading": h} for i, r, h in toc],
    }


# ---------- 사례 모아보기 ----------


@router.get("/cases", summary="아직 묶지 않은 사례 (LR-12)",
            description="\"법무 검토 필요\" 표시가 있는 보고서로 법무에 넘어온 건 중 어느 묶음에도 없는 건. 최근 접수순 200건까지. "
            "q가 있으면 광고 문구·제목에 그 말이 든 건만")  # fmt: skip
def list_cases(user: Lawyer, q: Annotated[str | None, Query(max_length=100)] = None, db: DbSession = Depends(get_db)):
    stmt = flagged_submissions(db).where(~LegalSubmission.id.in_(select(BundleCase.submission_id)))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(Report.reviewed_text.ilike(like) | Review.title.ilike(like))
    rows = db.execute(stmt.order_by(LegalSubmission.sent_at.desc(), LegalSubmission.id.desc()).limit(200)).all()
    return {"items": [case_view(*row) for row in rows]}


@router.get("/bundles", summary="사례 묶음 목록",
            description="해석 작성 중(DRAFTING)이 먼저, 그다음 규칙 등록됨(REGISTERED). 각각 최근에 바뀐 순. q는 묶음 이름·묶은 이유 검색")  # fmt: skip
def list_bundles(
    user: Lawyer,
    q: Annotated[str | None, Query(max_length=100)] = None,
    status: Literal["DRAFTING", "REGISTERED"] | None = None,
    db: DbSession = Depends(get_db),
):
    stmt = select(CaseBundle)
    if status:
        stmt = stmt.where(CaseBundle.status == status)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(CaseBundle.name.ilike(like) | CaseBundle.note.ilike(like))
    bundles = db.scalars(stmt.order_by((CaseBundle.status == DRAFTING).desc(), CaseBundle.updated_at.desc(), CaseBundle.id)).all()
    counts = case_counts(db, [b.id for b in bundles])
    users = users_by_id(db, {u for b in bundles for u in (b.created_by, b.registered_by)})
    return {"items": [bundle_summary(b, counts.get(b.id, 0), users) for b in bundles]}


class NewBundle(CamelModel):
    name: Name
    note: Short | None = None
    submission_ids: SubmissionIds


@router.post("/bundles", status_code=201, summary="새 묶음 만들기 (LR-16~18)",
             description="name 필수(같은 이름이면 409 DUPLICATE_NAME). 고른 건이 사례가 될 수 없으면 404, 이미 묶였으면 409 ALREADY_BUNDLED")  # fmt: skip
def create_bundle(body: NewBundle, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    name = body.name.strip("‘’'\" ")
    if not name:
        raise ApiError(422, "VALIDATION_ERROR", "묶음 이름을 입력해 주세요.", field_errors=[{"field": "name", "code": "REQUIRED"}])
    if db.scalar(select(CaseBundle.id).where(func.lower(CaseBundle.name) == name.lower())):
        raise ApiError(409, "DUPLICATE_NAME", "같은 이름의 묶음이 있습니다. 기존 묶음에 넣거나 다른 이름을 써 주세요.")
    now = utcnow()
    b = CaseBundle(id=new_id(db, "bnd"), name=name, note=body.note or None, status=DRAFTING, in_training=True,
                   provisions=[], created_by=user.id, created_at=now, updated_at=now)  # fmt: skip
    db.add(b)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "DUPLICATE_NAME", "같은 이름의 묶음이 있습니다. 기존 묶음에 넣거나 다른 이름을 써 주세요.")
    n = take_cases(db, b, body.submission_ids, now)
    add_event(db, b.id, user.id, "CREATED", f"사례 {n}건")
    db.commit()
    return bundle_detail(db, b)


@router.get("/bundles/{bundleId}", summary="묶음 열기·규칙 상세 (LR-25, LR-38)")
def get_bundle(bundleId: str, user: Lawyer, db: DbSession = Depends(get_db)):
    return bundle_detail(db, get_bundle_or_404(db, bundleId))


class Draft(CamelModel):
    """[임시 저장]·[규칙으로 등록]에서 보내는 해석. 임시 저장은 빈칸을 허용한다."""

    expression: Short | None = None
    meaning: Short | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None
    result: Literal["NEEDS_FIX", "UNSUITABLE"] | None = None
    provision_ids: list[str] | None = None
    in_training: bool | None = None


def apply_draft(db: DbSession, b: CaseBundle, body: Draft) -> None:
    sent = body.model_fields_set
    for field in ("expression", "meaning", "reason"):
        if field in sent:
            setattr(b, field, (getattr(body, field) or "").strip("‘’ ") or None)
    if "result" in sent:
        b.result = body.result
    if "in_training" in sent and body.in_training is not None:
        b.in_training = body.in_training
    if "provision_ids" in sent and body.provision_ids is not None:
        b.provisions = provision_snapshot(db, b, body.provision_ids)


@router.patch("/bundles/{bundleId}", summary="[임시 저장] (LR-32)",
              description="보낸 칸만 바꾼다. 빈칸도 저장한다. 규칙으로 등록된 묶음이면 409")  # fmt: skip
def save_bundle(bundleId: str, body: Draft, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    b = get_bundle_or_404(db, bundleId, lock=True)
    require_drafting(b)
    apply_draft(db, b, body)
    b.updated_at = utcnow()
    db.commit()
    return bundle_detail(db, b)


class CaseIds(CamelModel):
    submission_ids: SubmissionIds


@router.post("/bundles/{bundleId}/cases", summary="묶음에 사례 넣기 (LR-19·20, LR-28·29)",
             description="해석 작성 중인 묶음에만. 고른 건이 이미 묶였으면 409 ALREADY_BUNDLED")  # fmt: skip
def add_cases(bundleId: str, body: CaseIds, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    b = get_bundle_or_404(db, bundleId, lock=True)
    require_drafting(b)
    n = take_cases(db, b, body.submission_ids, utcnow())
    add_event(db, b.id, user.id, "CASES_ADDED", f"사례 {n}건")
    db.commit()
    return bundle_detail(db, b)


@router.delete("/bundles/{bundleId}/cases/{submissionId}", summary="사례 빼기 (LR-30·31)",
               description="뺀 건은 '아직 묶지 않은 건'으로 돌아간다. 해석 작성 중인 묶음에만")  # fmt: skip
def remove_case(bundleId: str, submissionId: str, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    b = get_bundle_or_404(db, bundleId, lock=True)
    require_drafting(b)
    row = db.get(BundleCase, submissionId)
    if row is None or row.bundle_id != b.id:
        raise ApiError(404, "NOT_FOUND", "이 묶음에 없는 사례입니다.")
    db.delete(row)
    b.updated_at = utcnow()
    add_event(db, b.id, user.id, "CASE_REMOVED", None)
    db.commit()
    return bundle_detail(db, b)


class ProvisionId(CamelModel):
    provision_id: Text


@router.post("/bundles/{bundleId}/provisions", summary="[사례 묶음에 근거로 추가] (LR-7~9)",
             description="법령 원문 팝업에서 고른 조문을 근거 조문 끝에 붙인다. 이미 있으면 409 ALREADY_ADDED")  # fmt: skip
def add_provision(bundleId: str, body: ProvisionId, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    b = get_bundle_or_404(db, bundleId, lock=True)
    require_drafting(b)
    ids = [p["provisionId"] for p in b.provisions]
    if body.provision_id in ids:
        raise ApiError(409, "ALREADY_ADDED", "이미 이 묶음의 근거 조문에 들어 있습니다.")
    b.provisions = provision_snapshot(db, b, [*ids, body.provision_id])
    b.updated_at = utcnow()
    db.commit()
    return bundle_detail(db, b)


@router.post("/bundles/{bundleId}/register", summary="[규칙으로 등록] (LR-34~37)",
             description="보낸 해석을 저장한 뒤 규칙으로 등록한다. 표현·해석·이유·적용 결과·근거 조문 1개 이상·사례 1건 이상이 모두 있어야 한다 "
             "(빠지면 422, fieldErrors에 빠진 칸). 등록한 규칙은 지울 수 없고 학습 자료에서 빼기만 할 수 있다")  # fmt: skip
def register_bundle(bundleId: str, body: Draft, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    b = get_bundle_or_404(db, bundleId, lock=True)
    require_drafting(b)
    apply_draft(db, b, body)
    missing = [f for f, v in (("expression", b.expression), ("meaning", b.meaning), ("reason", b.reason),
                              ("result", b.result), ("provisionIds", b.provisions)) if not v]  # fmt: skip
    if not case_counts(db, [b.id]).get(b.id):
        missing.append("cases")
    if missing:
        b.updated_at = utcnow()
        db.commit()  # 적은 내용은 임시 저장해 두고 빈칸을 알린다
        raise ApiError(422, "VALIDATION_ERROR", "규칙으로 등록하려면 빈칸을 모두 채워 주세요.",
                       field_errors=[{"field": f, "code": "REQUIRED"} for f in missing])  # fmt: skip
    now = utcnow()
    b.status, b.registered_by, b.registered_at, b.updated_at = REGISTERED, user.id, now, now
    add_event(db, b.id, user.id, "REGISTERED", "AI 학습 자료 포함" if b.in_training else "AI 학습 자료 제외")
    db.commit()
    return bundle_detail(db, b)


# ---------- 사내 검토 규칙 ----------


def registered_rules(db: DbSession, *, training_only: bool = False) -> list[CaseBundle]:
    stmt = select(CaseBundle).where(CaseBundle.status == REGISTERED)
    if training_only:
        stmt = stmt.where(CaseBundle.in_training.is_(True))
    return list(db.scalars(stmt.order_by(CaseBundle.registered_at.desc(), CaseBundle.id.desc())))


@router.get("/rules", summary="사내 검토 규칙 목록 (LR-36)", description="최근 등록순. trainingCount는 AI 학습 자료에 든 규칙 수")
def list_rules(user: Lawyer, db: DbSession = Depends(get_db)):
    rules = registered_rules(db)
    counts = case_counts(db, [b.id for b in rules])
    users = users_by_id(db, {u for b in rules for u in (b.created_by, b.registered_by)})
    return {"items": [bundle_summary(b, counts.get(b.id, 0), users) for b in rules],
            "trainingCount": sum(b.in_training for b in rules)}  # fmt: skip


class Training(CamelModel):
    in_training: bool


@router.patch("/rules/{bundleId}", summary="AI 학습 자료 넣기·빼기 (LR-39~41)", description="규칙으로 등록된 묶음만. 바뀌면 변경 기록을 남긴다")
def set_training(bundleId: str, body: Training, user: Lawyer, db: DbSession = Depends(get_db)):
    lock_actor(db, user, "LEGAL")
    b = get_bundle_or_404(db, bundleId, lock=True)
    if b.status != REGISTERED:
        raise ApiError(409, "STATE_CONFLICT", "규칙으로 등록한 뒤에 바꿀 수 있습니다.")
    if b.in_training != body.in_training:
        b.in_training, b.updated_at = body.in_training, utcnow()
        add_event(db, b.id, user.id, "TRAINING_ON" if body.in_training else "TRAINING_OFF")
    db.commit()
    return bundle_detail(db, b)


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TRAINING_COLUMNS = [("규칙", 40), ("해석", 50), ("그렇게 보는 이유", 60), ("적용 결과", 12), ("근거 조문", 60),
                    ("참고 사례", 70), ("등록자", 12), ("등록일", 18)]  # fmt: skip


def training_workbook(db: DbSession, rules: list[CaseBundle]) -> bytes:
    """학습 자료 엑셀: 규칙 1건 = 1줄. 근거 조문·참고 사례가 여러 개면 한 칸 안에서 줄을 바꾼다."""
    users = users_by_id(db, {b.registered_by for b in rules})
    buf = io.BytesIO()
    book = xlsxwriter.Workbook(buf, {"in_memory": True})
    sheet = book.add_worksheet("사내 검토 규칙")
    head = book.add_format({"bold": True, "bg_color": "#E8EEF8", "border": 1, "valign": "top"})
    cell = book.add_format({"text_wrap": True, "valign": "top", "border": 1})
    for col, (title, width) in enumerate(TRAINING_COLUMNS):
        sheet.write(0, col, title, head)
        sheet.set_column(col, col, width)
    sheet.freeze_panes(1, 0)
    for r, b in enumerate(rules, start=1):
        cases = db.execute(
            flagged_submissions(db).join(BundleCase, BundleCase.submission_id == LegalSubmission.id)
            .where(BundleCase.bundle_id == b.id).order_by(LegalSubmission.sent_at)
        ).all()  # fmt: skip
        registered = to_kst(b.registered_at)
        values = [
            rule_title(b),
            interpretation(b) or "",
            b.reason or "",
            RESULT_LABEL.get(b.result or "", ""),
            "\n".join(f"{p['docTitle']} {p['ref']}: {p['text']}".strip() for p in b.provisions),
            "\n".join(f"“{rep.reviewed_text}” ({rev.title})" for _, rep, rev in cases),
            (users.get(b.registered_by).name if users.get(b.registered_by) else ""),
            registered.strftime("%Y.%m.%d %H:%M") if registered else "",
        ]
        for col, value in enumerate(values):
            sheet.write_string(r, col, value, cell)
    book.close()
    return buf.getvalue()


@router.get("/rules/training.xlsx", summary="학습 자료 내려받기 (LR-42~44)",
            description="AI 학습 자료에 든 규칙만 엑셀 1개로. 하나도 없으면 409 NO_TRAINING_RULES")  # fmt: skip
def download_training(user: Lawyer, db: DbSession = Depends(get_db)):
    rules = registered_rules(db, training_only=True)
    if not rules:
        raise ApiError(409, "NO_TRAINING_RULES", "AI 학습 자료에 넣은 규칙이 없습니다.")
    stamp = datetime.now(KST).strftime("%Y%m%d")
    filename = f"cosafy_training_rules_{stamp}.xlsx"
    return Response(training_workbook(db, rules), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})  # fmt: skip
