"""마케팅 보고서 화면의 끝 처리 버튼. 설계서 3장 '업무 상태'·6장.

POST /reviews/{reviewId}/close               [게시 및 완료]·[심의 취소] (200)

법무 검토 요청은 버튼 없이 적합 보고서가 나오면 자동으로 생긴다 (legal_handoff.py). 작성자만, Idempotency-Key를 받는다. 버튼을 누를 수 있는지는 상세 화면과 같은 allowedActions 규칙(state.py)으로 판단한다.
"""

from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session as DbSession

from app.core.activity import log_activity
from app.core.deps import Marketer, get_db, lock_actor
from app.core.idempotency import IdemKey, run_idempotent
from app.core.schemas import CamelModel
from app.core.security import utcnow
from app.core.times import to_kst
from app.reviews import codes as C
from app.reviews.runs import expire_if_timed_out
from app.reviews.state import get_review_or_404, load_state, require_action

router = APIRouter()


class CloseRequest(CamelModel):
    close_type: Literal["PUBLISHED", "CANCELED"]


@router.post(
    "/reviews/{reviewId}/close",
    summary="끝 처리: [게시 및 완료](PUBLISHED)·[심의 취소](CANCELED)",
    description="PUBLISHED: 검토 의견을 받고 게시 가능으로 정한 건. "
    "CANCELED: 부적합, 검토 의견 후 수정 필요, 또는 재시도할 수 없는 오류로 첫 심의가 실패한 건. "
    "허용되지 않는 상태 409 STATE_CONFLICT, 이미 끝난 건 409 REVIEW_CLOSED. 이후 모든 버튼이 사라진다",
)
def close_review(
    reviewId: str,
    body: CloseRequest,
    user: Marketer,
    db: DbSession = Depends(get_db),
    idempotency_key: IdemKey = None,
):
    def work():
        lock_actor(db, user, "MARKETING")
        review = get_review_or_404(db, reviewId, lock=True)
        state = load_state(db, review)
        if expire_if_timed_out(db, state.run):
            state = load_state(db, review)
        require_action(state, user, C.CLOSE_ACTION[body.close_type])
        now = utcnow()
        review.closed_type, review.closed_at, review.updated_at = body.close_type, now, now
        log_activity(db, user.id, "REVIEW_CLOSED", review.title)
        return 200, {"reviewId": review.id, "closeType": review.closed_type, "closedAt": to_kst(review.closed_at)}

    payload = {"reviewId": reviewId, **body.model_dump(by_alias=True)}
    return run_idempotent(db, user.id, idempotency_key, payload, work)
