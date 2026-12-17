"""AI 추천 문구(RA_SUGGEST) 기록 읽기·쓰기.

review_runs.suggestion에 저장하는 모양
- 추천 결과: {outcome, reason, items: [{text, reason}], neededInfo: [{code, label, reason}], excluded: [{reason}], status}
- 가드레일 거절: {reply: {type, reason, message}, status: null}
- 입력란 임시 저장: 고른 문구가 있는 추천에만 draft: {itemIndex, text}. 검토 건마다 하나
- 예전 행: {text, rationale, status}. 읽을 때 추천 결과 모양으로 바꾼다 (normalize)

status는 추천 문구가 있을 때만 PENDING → RECHECKED(재심의) 또는 DISMISSED(닫기)로 바뀌고, 나머지 결과는 null이다.
이어서 추천받아도 앞선 추천은 PENDING으로 남아 재심의할 수 있다. 재심의하거나 닫으면 남은 추천을 모두 닫으므로,
PENDING은 항상 최신 보고서에서 받은 추천뿐이다.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.core.security import utcnow
from app.core.times import to_kst
from app.models import Report, ReviewRun
from app.reviews import codes as C


def normalize(saved: dict) -> dict:
    if "text" in saved:  # 예전 행
        return {
            "outcome": C.SUGGESTED, "reason": saved["rationale"], "neededInfo": [], "excluded": [],
            "items": [{"text": saved["text"], "reason": saved["rationale"]}], "status": saved.get("status"),
        }  # fmt: skip
    return saved


def is_pending(run: ReviewRun) -> bool:
    """재심의할 수 있는 추천 문구가 남아 있는지."""
    return bool(run.stage == C.RA_SUGGEST and run.suggestion and run.suggestion.get("status") == C.SUGGESTION_PENDING)


def suggest_runs(db: DbSession, review_id: str) -> list[ReviewRun]:
    """검토 건의 추천 실행 전부, 오래된 순."""
    return list(db.scalars(
        select(ReviewRun)
        .where(ReviewRun.review_id == review_id, ReviewRun.stage == C.RA_SUGGEST)
        .order_by(ReviewRun.created_at, ReviewRun.id)
    ))  # fmt: skip


def open_suggestion(latest: ReviewRun | None, runs: list[ReviewRun]) -> ReviewRun | None:
    """화면에 보여 줄 확인 대기 추천 중 가장 최근 것. 실행 중이거나 추천 단계가 아니면 None."""
    if latest is None or latest.stage != C.RA_SUGGEST or latest.status in C.ACTIVE:
        return None
    return next((run for run in reversed(runs) if is_pending(run)), None)


def previous_texts(db: DbSession, run: ReviewRun) -> list[str]:
    """Agent에 보낼 이전 추천 문구 (중복 방지). 이 실행보다 먼저 받은 것 전부."""
    texts = [
        item["text"]
        for r in suggest_runs(db, run.review_id) if r.id != run.id and r.suggestion
        for item in normalize(r.suggestion).get("items", [])
    ]  # fmt: skip
    return list(dict.fromkeys(texts))


def close_pending(db: DbSession, chosen: ReviewRun, status: str) -> None:
    """고른 추천을 status로 바꾸고, 같은 검토 건에 남아 있는 다른 확인 대기 추천은 닫는다."""
    now = utcnow()
    for run in suggest_runs(db, chosen.review_id):
        if is_pending(run):
            run.suggestion = {**run.suggestion, "status": status if run.id == chosen.id else C.SUGGESTION_DISMISSED}
            run.updated_at = now


def save_draft(db: DbSession, chosen: ReviewRun, draft: dict) -> None:
    """고른 문구와 입력란 내용을 저장한다. 입력란은 하나라서 다른 추천에 있던 임시 저장은 지운다."""
    for run in suggest_runs(db, chosen.review_id):
        if run.id == chosen.id:
            run.suggestion = {**run.suggestion, "draft": draft}
        elif run.suggestion and "draft" in run.suggestion:
            run.suggestion = {k: v for k, v in run.suggestion.items() if k != "draft"}


def history_view(runs: list[ReviewRun], report: Report | None) -> list[dict]:
    """최신 보고서에서 받은 추천 기록, 오래된 순. 다시 시도한 실패는 새 실행으로 대신한다."""
    if report is None:
        return []
    retried = {run.retry_of for run in runs if run.retry_of}
    result = []
    for run in runs:
        if run.created_at < report.created_at or run.id in retried:
            continue
        saved = normalize(run.suggestion) if run.suggestion else {}
        request = run.suggest_request or {}
        result.append({
            "runId": run.id,
            "runStatus": run.status,
            "emphasisPoints": request.get("emphasisPoints", []),
            "baseCopy": request.get("baseCopy"),
            "additionalProductInfo": request.get("additionalProductInfo", {}),
            "skippedInfo": request.get("skippedInfo", []),
            "suggestion": {k: saved[k] for k in ("outcome", "reason", "items", "neededInfo", "excluded")} if "outcome" in saved else None,
            "reply": saved.get("reply"),
            "canRecheck": is_pending(run),
            "draft": run.suggestion.get("draft") if is_pending(run) else None,
            "error": {"code": run.error_code, "message": run.error_message, "retryable": bool(run.error_retryable)} if run.error_code else None,
            "createdAt": to_kst(run.created_at),
            "finishedAt": to_kst(run.finished_at),
        })  # fmt: skip
    return result
