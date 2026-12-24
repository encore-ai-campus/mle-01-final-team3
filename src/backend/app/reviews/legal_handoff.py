"""적합 보고서는 법무 검토로 자동으로 넘긴다 (업무 흐름 변경: 적합 시 법무 검토 자동 전환).

AI 심의·재심의 결과가 적합이면, 완료 통지를 저장하는 같은 트랜잭션에서 그 보고서로 법무 검토 요청(검토 대기)을
만들고 법무팀 전체에 알린다. 마케팅 담당자가 [법무 검토 요청]·[요청 안 함]을 고르던 단계는 없어졌다.

- 보낸 사람(sender_id)은 검토 건 작성자다. 담당 건 이관 때 이 값도 받는 사람으로 바뀌어 검토 의견 알림이 그쪽으로 간다.
- 같은 보고서로는 한 번만 요청된다 (legal_submissions.report_run_id UNIQUE). 재심의로 새 적합 보고서가 나오면 새 요청이 생긴다.
- 잠금 순서: 호출한 쪽(완료 통지)이 검토 건 → 실행 순서로 잠근 뒤 부른다. 새 행만 만들므로 다른 법무 요청 행은 잠그지 않는다.
- 알림은 법무팀 전원에게만 보낸다 (SUBMISSION_RECEIVED). 작성자 알림은 보내지 않는다 (팀 결정).
- 접수하면서 사용 중인 사내 규칙과 대조해 결과를 저장한다 (rule_checks, 법무만 본다). 실패해도 접수는 그대로 된다.
- 활동 로그(LEGAL_SENT)는 보낸 사람과 같은 작성자 이름으로 남긴다 (팀 결정).
"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.core.activity import log_activity
from app.core.ids import new_id
from app.library.rule_check import save_rule_check
from app.models import LegalSubmission, Review, User
from app.notifications.service import notify
from app.reviews import codes as C


def submit_to_legal(db: DbSession, review: Review, report_run_id: str, now: datetime) -> LegalSubmission:
    """적합 보고서(report_run_id)로 법무 검토 요청을 만들고 활성 법무 담당자 전원에게 알린다. commit은 호출한 쪽에서."""
    sub = LegalSubmission(
        id=new_id(db, "sub"),
        review_id=review.id,
        report_run_id=report_run_id,
        sender_id=review.author_id,
        status=C.PENDING,
        sent_at=now,
    )
    db.add(sub)
    review.updated_at = now
    db.flush()  # 대조 결과가 이 요청 행을 가리키므로 먼저 저장한다
    save_rule_check(db, sub.id)
    legal_team = db.scalars(select(User.id).where(User.role == "LEGAL", User.status == "ACTIVE")).all()
    for legal_id in legal_team:
        notify(
            db, legal_id, "SUBMISSION_RECEIVED", f"[{review.title}] 새 검토 요청이 접수되었습니다.",
            review_id=review.id, submission_id=sub.id, menu="INBOX",
        )  # fmt: skip
    log_activity(db, review.author_id, "LEGAL_SENT", review.title)
    return sub
