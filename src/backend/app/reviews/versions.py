"""버전 이력: 한 검토 건의 심의 보고서 전체 (최신 버전부터). 검토함 펼치기와 보고서 나란히 보기가 함께 쓴다.

GET /reviews/{reviewId}/versions                  마케팅 (팀 공유라 다른 작성자 것도)
GET /legal-submissions/{submissionId}/versions    법무 (요청받은 보고서의 버전까지)

보고서마다 그 보고서로 한 법무 요청(상태·담당자·의견)을 함께 준다. 읽기 전용이고 상태를 바꾸지 않는다.
"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import aliased

from app.core.deps import Lawyer, Marketer, get_db
from app.core.errors import ApiError
from app.core.times import to_kst
from app.models import LegalSubmission, Report, Review, User
from app.reviews.state import report_view, user_ref

router = APIRouter()


def version_view(report: Report, legal: LegalSubmission | None, reviewer: User | None) -> dict:
    return {
        **report_view(report),
        "createdAt": to_kst(report.created_at),
        "legal": {
            "submissionId": legal.id,
            "legalStatus": legal.status,
            "reviewer": user_ref(reviewer),
            "sentAt": to_kst(legal.sent_at),
            "decidedAt": to_kst(legal.decided_at),
            "reason": legal.reason,
        } if legal else None,
    }  # fmt: skip


def version_list(db: DbSession, where) -> tuple[dict, list]:
    """조건에 맞는 검토 건 1개의 (응답, 조회한 행). 없으면 404.

    검토 건·작성자·보고서·법무 요청을 쿼리 한 번으로 읽는다 (DB가 멀면 왕복 1번이 약 0.2초).
    """
    author, reviewer = aliased(User), aliased(User)
    rows = db.execute(
        select(Review, author, Report, LegalSubmission, reviewer)
        .outerjoin(author, author.id == Review.author_id)
        .outerjoin(Report, Report.review_id == Review.id)
        .outerjoin(LegalSubmission, LegalSubmission.report_run_id == Report.run_id)
        .outerjoin(reviewer, reviewer.id == LegalSubmission.reviewer_id)
        .where(where)
        .order_by(Report.version.desc())
    ).all()
    if not rows:
        raise ApiError(404, "NOT_FOUND", "보고서를 찾을 수 없습니다.")
    review, writer = rows[0][:2]
    versions = [row[2:] for row in rows if row[2] is not None]  # 보고서가 아직 없으면 빈 목록
    return {
        "reviewId": review.id,
        "title": review.title,
        "productCategory": review.product_category,
        "author": user_ref(writer),
        "latestVersion": versions[0][0].version if versions else None,
        "items": [version_view(*row) for row in versions],
    }, versions


@router.get(
    "/reviews/{reviewId}/versions",
    summary="버전 이력 (마케팅, VH-2·VH-6·VH-10)",
    description="검토 건의 심의 보고서 전체, 최신 버전부터. 보고서마다 만든 시각(createdAt)과 그 보고서로 한 법무 요청 legal(없으면 null)",
)
def get_review_versions(reviewId: str, user: Marketer, db: DbSession = Depends(get_db)):
    return version_list(db, Review.id == reviewId)[0]


@router.get(
    "/legal-submissions/{submissionId}/versions",
    summary="버전 이력 (법무, VH-13·VH-15·VH-18)",
    description="요청받은 보고서와 그 이전 버전, 최신 버전부터. 요청 뒤에 새로 나온 버전은 items에 없고 latestVersion으로만 알 수 있다",
)
def get_submission_versions(submissionId: str, user: Lawyer, db: DbSession = Depends(get_db)):
    review_id = (
        select(Report.review_id)
        .join(LegalSubmission, LegalSubmission.report_run_id == Report.run_id)
        .where(LegalSubmission.id == submissionId)
        .scalar_subquery()
    )
    body, versions = version_list(db, Review.id == review_id)
    submitted = next(report.version for report, legal, _ in versions if legal and legal.id == submissionId)
    return {**body, "items": [item for item in body["items"] if item["version"] <= submitted]}
