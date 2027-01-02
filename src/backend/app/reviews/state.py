"""검토 건의 현재 상태와 버튼(allowedActions) 계산, 응답 모양 만들기.

검토 건 상태는 따로 저장하지 않고 DB 행에서 계산한다.
- 최근 실행: review_runs 중 가장 최근에 만든 것 (실패 포함) → runStatus, latestRunId
- 최신 보고서: reports 중 version이 가장 큰 것 → report, previousReport(version - 1)
- 확인 대기 추천 문구: 최근 실행이 끝난 RA_SUGGEST이고, 최신 보고서에서 받은 추천 중 status=PENDING인 것 (suggestions.py)
- 법무: legal_submissions 중 가장 최근 요청

버튼 규칙 (설계서 3장·7장):
| 상태 | 버튼 |
| 끝남(closed) · 실행 중 · 작성자가 아님 | [] |
| 심의·재심의 실패, 재시도 가능 (한도 전) | RETRY_RUN (+ 보고서가 있으면 CANCEL) |
| 심의·재심의 실패, 재시도 불가 또는 한도 다 씀 | CANCEL |
| 확인 대기 추천 문구 (최근 추천이 실패해도 앞선 추천이 있으면) | RECHECK_SUGGESTION, DISMISS_SUGGESTION. 이어서 추천받기도 가능 |
| 추천 실패, 확인 대기 추천 문구 없음 | 추천받기 전 버튼 (+ 재시도 가능하면 RETRY_RUN) |
| 최신 보고서로 법무 검토 대기·검토 중 (적합이면 자동 요청) | [] |
| 최신 보고서로 검토 의견 받음 | PUBLISH, RUN_RA, CANCEL |
| 부적합 | RUN_RA, CANCEL |
적합 보고서는 완료 통지 때 법무 검토 요청이 자동으로 생긴다 (legal_handoff.py). 마케팅의 [법무 검토 요청]·[요청 안 함]은 없다.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.core.errors import ApiError
from app.core.times import to_kst
from app.models import LegalSubmission, Report, Review, ReviewRun, User
from app.reviews import codes as C
from app.reviews.attachments import review_attachment_list
from app.reviews.facts import evidence_view, may_publish
from app.reviews.suggestions import history_view, normalize, open_suggestion, suggest_runs

# ---------- 조회 ----------


def latest_run(db: DbSession, review_id: str) -> ReviewRun | None:
    return db.scalars(
        select(ReviewRun)
        .where(ReviewRun.review_id == review_id)
        .order_by(ReviewRun.created_at.desc())
        .limit(1)
    ).first()


def current_report(db: DbSession, review_id: str) -> Report | None:
    return db.scalars(
        select(Report).where(Report.review_id == review_id).order_by(Report.version.desc()).limit(1)
    ).first()


def report_of_version(db: DbSession, review_id: str, version: int) -> Report | None:
    return db.scalars(select(Report).where(Report.review_id == review_id, Report.version == version)).first()


def latest_legal(db: DbSession, review_id: str) -> LegalSubmission | None:
    return db.scalars(
        select(LegalSubmission)
        .where(LegalSubmission.review_id == review_id)
        .order_by(LegalSubmission.sent_at.desc())
        .limit(1)
    ).first()


@dataclass
class ReviewState:
    review: Review
    author: User | None
    run: ReviewRun | None
    report: Report | None
    legal: LegalSubmission | None
    suggest_runs: list[ReviewRun]
    fact_check: dict | None = None  # 최신 보고서를 만든 실행이 남긴 제품 사실 확인 결과

    @property
    def open_suggestion(self) -> ReviewRun | None:
        return open_suggestion(self.run, self.suggest_runs)

    @property
    def actions(self) -> list[str]:
        """작성자 기준 버튼. 다른 사람에게는 actions_for()가 빈 배열을 준다."""
        return base_actions(self.review, self.run, self.report, self.legal, self.open_suggestion is not None, self.fact_check)

    def actions_for(self, user: User) -> list[str]:
        return self.actions if self.review.author_id == user.id else []


def load_state(db: DbSession, review: Review) -> ReviewState:
    report = current_report(db, review.id)
    made = db.get(ReviewRun, report.run_id) if report else None
    return ReviewState(
        review=review,
        author=db.get(User, review.author_id) if review.author_id else None,
        run=latest_run(db, review.id),
        report=report,
        legal=latest_legal(db, review.id),
        suggest_runs=suggest_runs(db, review.id),
        fact_check=(made.suggest_request or {}).get("factCheck") if made else None,
    )


def get_review_or_404(db: DbSession, review_id: str, *, lock: bool = False) -> Review:
    """lock=True면 행을 잠근다(FOR UPDATE). 같은 검토 건의 상태를 바꾸는 요청이 동시에 오면 차례로 처리한다."""
    review = db.get(Review, review_id, with_for_update=lock or None, populate_existing=lock)
    if review is None:
        raise ApiError(404, "NOT_FOUND", "보고서를 찾을 수 없습니다.")
    return review


# ---------- 버튼 ----------


def base_actions(
    review: Review, run: ReviewRun | None, report: Report | None, legal: LegalSubmission | None, has_suggestion: bool,
    fact_check: dict | None = None,
) -> list[str]:
    if review.closed_type or run is None or run.status in C.ACTIVE:
        return []
    if has_suggestion:
        return [C.RECHECK_SUGGESTION, C.DISMISS_SUGGESTION]
    if run.status == C.FAILED and run.stage == C.RA_SUGGEST and report is not None:
        # 추천은 횟수 제한이 없으므로 재시도 한도를 다 써도 새로 요청할 수 있다
        retry = [C.RETRY_RUN] if run.error_retryable and (run.attempt or 1) < C.MAX_ATTEMPT else []
        return retry + _report_actions(report, legal, fact_check)
    if run.status == C.FAILED:
        # 입력 문제(다시 해도 같은 결과)이거나 재시도 한도(최초 실행별 2회)를 다 썼으면 심의 취소만.
        # 한도를 다 쓴 실행에 [다시 검토]를 보이면 눌러도 409라 막다른 상태가 된다 (설계서 3장·7장)
        if not run.error_retryable or (run.attempt or 1) >= C.MAX_ATTEMPT:
            return [C.CANCEL]
        return [C.RETRY_RUN, C.CANCEL] if report else [C.RETRY_RUN]
    return _report_actions(report, legal, fact_check) if report else []


def _report_actions(report: Report, legal: LegalSubmission | None, fact_check: dict | None = None) -> list[str]:
    """최신 보고서 기준 버튼."""
    if legal is not None and legal.report_run_id == report.run_id:
        if legal.status != C.OPINION_SENT:
            return []
        if not may_publish(report, fact_check):
            return [C.RUN_RA, C.CANCEL]
        if report.decision != C.SUITABLE:  # 사실 확인·법무 의견과 별개로 판정이 적합이어야 게시할 수 있다
            return [C.RUN_RA, C.CANCEL]
        return [C.PUBLISH, C.RUN_RA, C.CANCEL]
    if report.decision == C.UNSUITABLE:
        return [C.RUN_RA, C.CANCEL]
    # 적합 보고서는 완료 통지 때 법무 검토 요청이 자동으로 생겨 위의 법무 분기에서 처리된다.
    # 마케팅 담당자가 고르던 [법무 검토 요청]·[요청 안 함]은 없어졌다 (자동 전환 전 데이터만 여기로 온다)
    return []


def require_suggest(state: ReviewState, user: User) -> None:
    """추천 요청. RUN_RA가 있을 때와, 확인 대기 추천이 있어 이어서 추천받을 때 가능하다."""
    require_action(state, user, C.RECHECK_SUGGESTION if state.open_suggestion else C.RUN_RA)


def require_author(state: ReviewState, user: User) -> None:
    if state.review.author_id != user.id:
        raise ApiError(403, "FORBIDDEN", "작성자만 사용할 수 있습니다.")
    if state.review.closed_type:
        raise ApiError(409, "REVIEW_CLOSED", "이미 끝난 검토 건입니다.")


def require_action(state: ReviewState, user: User, action: str) -> None:
    require_author(state, user)
    if action not in state.actions:
        raise ApiError(409, "STATE_CONFLICT", "현재 상태에서는 할 수 없는 작업입니다. 최신 상태를 다시 조회해 주세요.")


# ---------- 응답 모양 ----------


def user_ref(user: User | None) -> dict | None:
    return {"userId": user.id, "name": user.name} if user else None


def accepted_view(run: ReviewRun) -> dict:
    """202 접수 응답 (설계서 7장)."""
    return {"reviewId": run.review_id, "runId": run.id, "stage": run.stage, "runStatus": run.status}


def run_view(run: ReviewRun) -> dict:
    """GET /review-runs/{runId} 응답."""
    error = None
    if run.error_code:
        error = {"code": run.error_code, "message": run.error_message, "retryable": bool(run.error_retryable)}
    return {
        **accepted_view(run),
        "attempt": run.attempt,
        "updatedAt": to_kst(run.updated_at),
        "startedAt": to_kst(run.started_at),
        "finishedAt": to_kst(run.finished_at),
        "error": error,
    }


def report_view(report: Report) -> dict:
    return {
        "runId": report.run_id,
        "stage": report.stage,
        "version": report.version,
        "reviewedText": report.reviewed_text,
        "decision": report.decision,
        "summary": report.summary,
        "improvementNote": report.improvement_note,
        "findings": report.findings,
        "legalCheckFlags": report.legal_check_flags,  # 1건 이상이면 "법무 검토 필요" 표시
    }


def detail_view(db: DbSession, state: ReviewState, user: User) -> dict:
    """GET /reviews/{reviewId} 응답 (설계서 6장 '결과 보고서 조회 API 상세')."""
    review, report, run, legal = state.review, state.report, state.run, state.legal

    previous = None
    if report is not None and report.version > 1:
        prev = report_of_version(db, review.id, report.version - 1)
        if prev is not None:
            previous = report_view(prev)

    suggestion = None
    if (sug_run := state.open_suggestion) is not None and review.author_id == user.id:      # 추천 기록은 작성자에게만 보인다
        sug = normalize(sug_run.suggestion)
        suggestion = {
            "runId": sug_run.id,
            # text·rationale은 추천 문구가 1개이던 화면용 (첫 번째 문구). 새 화면은 items를 쓴다
            "text": sug["items"][0]["text"],
            "rationale": sug["items"][0]["reason"],
            "reason": sug["reason"],
            "items": sug["items"],
            "createdAt": to_kst(sug_run.finished_at),
        }
    is_author = review.author_id == user.id

    legal_view = None
    if legal is not None:
        legal_view = {
            "submissionId": legal.id,
            "legalStatus": legal.status,
            "reviewer": user_ref(db.get(User, legal.reviewer_id)) if legal.reviewer_id else None,
            "sentAt": to_kst(legal.sent_at),
            "decidedAt": to_kst(legal.decided_at),
            "reason": legal.reason,
            "factEvidence": evidence_view(state.fact_check) if is_author and report is not None and legal.report_run_id == report.run_id else None,
        }

    return {
        "reviewId": review.id,
        "title": review.title,
        "productCategory": review.product_category,
        "channel": review.channel,
        "mainIngredients": review.main_ingredients or [],
        "recognitionNo": review.recognition_no,
        "netWeight": review.net_weight,  # 실제 내용량. 없으면 null
        "shelfLife": review.shelf_life,  # 실제 소비기한. 없으면 null
        "text": review.text,
        # 지금(또는 마지막으로) 심의하는 문구. 재심의면 추천·직접 수정 문구, 그 외는 원문 (runs.run_input_text와 같은 규칙)
        "reviewingText": run.input_text if run is not None and run.stage == C.RA_RECHECK and run.input_text else review.text,
        "attachments": review_attachment_list(db, review.id),
        "author": user_ref(state.author),
        "createdAt": to_kst(review.created_at),
        "runStatus": run.status if run else None,
        "latestRunId": run.id if run else None,
        "report": report_view(report) if report else None,
        "previousReport": previous,
        "suggestion": suggestion,
        # 추천 기록과 추가 제품 정보는 작성자에게만 보인다
        "suggestionHistory": history_view(state.suggest_runs, report) if is_author else [],
        "additionalProductInfo": review.additional_product_info if is_author else {},
        "legal": legal_view,
        "closeType": review.closed_type,
        "closedAt": to_kst(review.closed_at),
        "allowedActions": state.actions_for(user),
    }
