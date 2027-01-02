"""Agent → 백엔드 실행 완료 통지. POST /internal/v1/review-runs/{runId}/completion (설계서 6장 '연동 방향').

처리 순서
1. 서비스 인증 (Authorization: Bearer {AGENT_TOKEN}) → 401
2. 형식 검사 (필수·빈 값·타입) → 422 VALIDATION_ERROR
3. 검토 건 → 실행 순서로 행 잠금. 실행 ID·검토 건 일치 → 없거나 다르면 404
4. 180초가 지났으면 RUN_TIMEOUT으로 먼저 확정
5. 이미 확정된 실행: 같은 runStatus면 200(다시 처리하지 않음), 다르면 409 STATE_CONFLICT
6. 내용 검사 (성공·실패 짝, 전체 판정, 부적합 문장 출처, 위반 유형 코드, schemaVersion) → 422
7. 저장. 보고서가 적합이면 같은 트랜잭션에서 법무 검토 요청을 자동으로 만들고 법무팀에 알린다 (legal_handoff.py)
8. 200 (실행 상태 응답과 같은 모양)
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session as DbSession

from app.core.deps import get_db, verify_agent_token
from app.core.errors import ApiError
from app.core.security import utcnow
from app.models import Report, Review, ReviewRun
from app.notifications.service import notify
from app.core.config import settings
from app.reviews import codes as C
from app.reviews.facts import DRAFT, PASSED, VERIFIED, evidence_flag, fact_check, fact_states, hold_after_change, only_draft_note, open_facts, open_places, pending_flag
from app.reviews.leftover import names_of
from app.reviews.legal_handoff import submit_to_legal
from app.reviews.runs import expire_if_timed_out, fail_run, lock_review_then_run, run_input_text
from app.reviews.schemas import ReportBody, RunCompletion, SuggestionBody
from app.reviews.state import current_report, run_view

router = APIRouter(dependencies=[Depends(verify_agent_token)])

# 가드레일 v3 결과 (RA-0031 확정 기준). 차단은 보고서를 만들지 않고 실패로만 남겨 UNSUITABLE·NO_EVIDENCE로 저장되지 않게 한다.
# 화면 문구는 백엔드가 정한다: 분류기가 정상 문구를 막을 수도 있어 사용자를 단정하지 않고, Agent 메시지에 섞일 수 있는 입력 원문도 남기지 않는다.
# 차단 사유마다 무엇을 고치면 되는지 알 수 있게 문구를 나눈다 (단정 표현 없이)
GUARDRAIL_PII_MESSAGE = "입력 내용에 민감한 정보를 요구하는 표현이 있어 심의할 수 없습니다. 문구를 확인해 주세요."
GUARDRAIL_INJECTION_MESSAGE = "입력 내용에 광고 문구가 아닌 AI 지시 문장이 있어 심의할 수 없습니다. 광고 문구만 새로 입력해 주세요."
GUARDRAIL_ERRORS = {
    "GUARDRAIL_PII_SOLICITATION": (GUARDRAIL_PII_MESSAGE, False),  # 주민등록번호·카드번호 등 민감정보 입력 유도
    "GUARDRAIL_PROMPT_INJECTION": (GUARDRAIL_INJECTION_MESSAGE, False),  # AI 판정 조작·내부 정보 탈취 요청
    "GUARDRAIL_UNSUPPORTED_LANGUAGE": (
        "지원하지 않는 언어라서 심의할 수 없습니다. 한국어 광고 문구로 요청해 주세요.", False
    ),  # 판독 불가. 지원 언어는 한국어·한영 혼합
    "GUARDRAIL_ERROR": ("입력 내용을 확인하는 중 문제가 생겼습니다. 잠시 후 다시 시도해 주세요.", True),  # 실행 오류, 검사 우회 없이 실패
}


def _invalid(message: str, field_errors: list[dict]) -> ApiError:
    return ApiError(422, "VALIDATION_ERROR", message, field_errors=field_errors)


def check_shape(run: ReviewRun, body: RunCompletion) -> None:
    """성공이면 report(RA_SUGGEST는 suggestion 또는 reply 하나)만, 실패면 error만."""
    if body.schema_version not in C.SUPPORTED_SCHEMA_VERSIONS:
        raise _invalid("지원하지 않는 schemaVersion입니다.", [{"field": "schemaVersion", "code": "INVALID"}])
    present = {name: getattr(body, name) is not None for name in ("report", "suggestion", "reply", "error")}
    if body.run_status == C.SUCCEEDED:
        need = "report"
        if run.stage == C.RA_SUGGEST:
            need = "reply" if present["reply"] and not present["suggestion"] else "suggestion"
    else:
        need = "error"
    errors = [] if present[need] else [{"field": need, "code": "REQUIRED"}]
    errors += [{"field": k, "code": "INVALID"} for k, v in present.items() if v and k != need]
    if errors:
        raise _invalid("실행 결과와 맞지 않는 필드가 있습니다. 성공이면 결과, 실패면 error만 보내 주세요.", errors)


def check_suggestion(sug: SuggestionBody) -> dict:
    """outcome별 필수 항목을 확인하고 저장할 모양으로 바꾼다."""
    if sug.outcome is None:  # 예전 형식 {text, rationale}
        if missing := [k for k in ("text", "rationale") if getattr(sug, k) is None]:
            raise _invalid("추천 결과 형식을 확인해 주세요.", [{"field": f"suggestion.{k}", "code": "REQUIRED"} for k in missing])
        items = [{"text": sug.text, "reason": sug.rationale}]
        return {"outcome": C.SUGGESTED, "reason": sug.rationale, "items": items, "neededInfo": [], "excluded": []}
    required = {C.SUGGESTED: "items", C.NEEDS_INFO: "neededInfo", C.SUGGESTION_UNSAFE: "excluded"}[sug.outcome]
    data = sug.model_dump(by_alias=True, include={"outcome", "reason", "items", "needed_info", "excluded"})
    errors = [{"field": f"suggestion.{k}", "code": "REQUIRED"} for k in ("reason", required) if not data[k]]
    errors += [{"field": f"suggestion.{k}", "code": "INVALID"} for k in ("items", "neededInfo") if k != required and data[k]]
    if errors:
        raise _invalid("추천 결과가 outcome과 맞지 않습니다.", errors)
    return data


def check_report(report: ReportBody) -> None:
    """전체 판정·부적합 문장 출처·위반 유형 코드. 어긴 곳을 한 번에 모두 알려 준다."""
    errors: list[dict] = []
    expected = C.UNSUITABLE if any(f.decision == C.UNSUITABLE for f in report.findings) else C.SUITABLE
    if report.decision != expected:
        errors.append({"field": "report.decision", "code": "INVALID"})
    for i, f in enumerate(report.findings):
        path = f"report.findings[{i}]"
        if f.decision == C.UNSUITABLE:
            if not f.sources:
                errors.append({"field": f"{path}.sources", "code": "REQUIRED"})
            if f.violation_code is None:
                errors.append({"field": f"{path}.violationCode", "code": "REQUIRED"})
            elif f.violation_code not in C.VIOLATION_CODES:
                errors.append({"field": f"{path}.violationCode", "code": "INVALID"})
        elif f.violation_code is not None:
            errors.append({"field": f"{path}.violationCode", "code": "INVALID"})
    if errors:
        raise _invalid("보고서 내용을 확인해 주세요. 판정·출처·위반 유형 규칙에 맞지 않습니다.", errors)


@router.post(
    "/review-runs/{runId}/completion",
    summary="실행 완료 통지 (Agent → 백엔드)",
    description="Authorization: Bearer {AGENT_TOKEN}. 실행 ID·검토 건 일치 확인, 같은 통지는 한 번만 처리. "
    "확정된 실행은 늦게 온 다른 결과로 덮어쓰지 않는다(409). 저장되면 200과 실행 상태",
)
def complete_run(runId: str, body: RunCompletion, db: DbSession = Depends(get_db)):
    # 검토 건 → 실행 순서로 잠근다 (보고서를 저장하면 reviews.updated_at도 바뀌므로, 요청 API와 같은 순서여야 교착이 없다)
    run = lock_review_then_run(db, runId)
    if run is None or run.review_id != body.review_id:
        raise ApiError(404, "NOT_FOUND", "실행을 찾을 수 없습니다.")

    if expire_if_timed_out(db, run):  # 180초가 지났으면 먼저 RUN_TIMEOUT으로 확정 (늦은 결과는 아래에서 409)
        db.commit()
        run = lock_review_then_run(db, runId)

    if run.status in (C.SUCCEEDED, C.FAILED):
        if run.status == body.run_status:
            db.rollback()
            return run_view(run)  # 같은 통지 재전송
        raise ApiError(409, "STATE_CONFLICT", "이미 확정된 실행입니다.")

    check_shape(run, body)
    if body.report is not None:
        check_report(body.report)
    suggestion = check_suggestion(body.suggestion) if body.suggestion is not None else None

    subject = db.get(Review, run.review_id)
    names = names_of(subject.title, subject.main_ingredients, subject.product_category)
    proof = body.verification
    if proof:
        expected = len(suggestion["items"]) if suggestion else int(body.report is not None)
        if len(proof.states) != expected:
            raise _invalid("검증 상태 수가 맞지 않습니다.", [{"field": "verification", "code": "INVALID"}])
        if suggestion:
            suggestion["factVersion"] = proof.version
            for i, state in enumerate(fact_states([x["text"] for x in suggestion["items"]], proof, body.claim_records, names)):
                item = suggestion["items"][i]
                item["verification"] = DRAFT if "[확인 필요]" in item["reason"] else state
                if body.claim_records and i < len(body.claim_records):
                    item["claims"] = [c.model_dump(by_alias=True) for c in body.claim_records[i].claims]

    now = utcnow()
    review = db.get(Review, run.review_id)
    run.started_at = run.started_at or now  # 202 처리보다 완료 통지가 먼저 온 경우
    run.updated_at = run.finished_at = now
    review.updated_at = now

    if body.run_status == C.FAILED:
        err = body.error
        message, retryable = GUARDRAIL_ERRORS.get(err.code, (err.message, err.retryable))
        fail_run(db, run, err.code, message, retryable)
    elif run.stage == C.RA_SUGGEST:
        # 보고서 대신 추천 결과만 저장 (판정 없음, 보고서·버전 그대로) → AI 추천 문구 창
        run.status = C.SUCCEEDED
        request = run.suggest_request or {}
        known = dict(review.additional_product_info)
        if suggestion is None:
            # 가드레일이 막은 입력은 남기지 않는다. 저장하면 다음 추천에도 계속 실려 매번 막힌다
            run.suggestion = {"reply": body.reply.model_dump(by_alias=True), "status": None}
            run.suggest_request = {**request, "baseCopy": None, "additionalProductInfo": {}}
        else:
            suggested = suggestion["outcome"] == C.SUGGESTED
            run.suggestion = {**suggestion, "status": C.SUGGESTION_PENDING if suggested else None}
            review.additional_product_info = {**review.additional_product_info, **request.get("additionalProductInfo", {})}
        if review.additional_product_info != known and (latest := current_report(db, review.id)):
            made = db.get(ReviewRun, latest.run_id)
            if settings.publish_fact_check == "required" or (made and (made.suggest_request or {}).get("factCheck")):
                hold_after_change(latest, made)
        has_copy = run.suggestion["status"] == C.SUGGESTION_PENDING
        notify(
            db, review.author_id, "RA_SUGGESTED",
            f"[{review.title}] 추천 문구 {len(suggestion['items'])}개가 준비되었습니다. 문구를 선택하면 수정하거나 재심의할 수 있습니다." if has_copy
            else f"[{review.title}] AI 추천 요청에 확인할 내용이 있습니다.",
            review_id=review.id, menu="INBOX",
        )  # fmt: skip
    else:
        # 이전 Agent는 reviewedText를 생략한다. 새 Agent는 정제된 검토 사본을 보낼 수 있다.
        latest = current_report(db, review.id)
        report = body.report
        flags = [f.model_dump(by_alias=True) for f in report.legal_check_flags]
        source = run.suggest_request or {}
        reviewed = report.reviewed_text or run_input_text(run, review)
        pending = bool((proof or settings.publish_fact_check == "required")
                       and report.improvement_note and "확인 필요" in report.improvement_note)
        pending |= bool(proof and proof.states != [VERIFIED])
        state = fact_states([reviewed], proof, body.claim_records, names)[0]      # 저장하는 문구 그대로 확인했는가
        if run.stage != C.RA_RECHECK and report.decision == C.SUITABLE and (proof or settings.publish_fact_check == "required"):
            pending |= state not in PASSED      # 최초 심의에도 재심의와 같은 조건을 쓴다
        if run.stage == C.RA_RECHECK and (proof is not None or settings.publish_fact_check == "required"):
            pending |= bool(proof is None or source.get("draft", True) or state not in PASSED or source.get("factVersion") != proof.version)
            run.suggest_request = {**source, "checkedVersion": proof.version if proof else None,
                                   "verification": DRAFT if pending else state}
        items = None
        if pending and state == DRAFT and report.decision == C.SUITABLE and only_draft_note(report.improvement_note):
            items = open_facts(reviewed, proof, body.claim_records, review)      # 등록 정보와 일치하면 법무가 증빙을 확인할 수 있다
        if proof or settings.publish_fact_check == "required":
            run.suggest_request = {**(run.suggest_request or {}), "factCheck": fact_check(DRAFT if pending else state, proof, reviewed, items)}
        if pending:
            flags.append(evidence_flag(items) if items else pending_flag(open_places(reviewed, body.claim_records)))
        db.add(
            Report(
                run_id=run.id,
                review_id=review.id,
                stage=run.stage,
                version=(latest.version + 1) if latest else 1,
                reviewed_text=reviewed,
                decision=report.decision,
                summary=report.summary,
                improvement_note=report.improvement_note,
                findings=[f.model_dump(by_alias=True) for f in report.findings],
                legal_check_flags=flags,
                created_at=now,
            )
        )
        run.status = C.SUCCEEDED
        if run.stage == C.RA_RECHECK:
            notify(
                db, review.author_id, "RA_COMPLETED",
                f"[{review.title}] 재심의 결과 {C.DECISION_LABEL[report.decision]}입니다.",
                review_id=review.id, menu="INBOX",
            )  # fmt: skip
        if report.decision == C.SUITABLE:
            # 적합이면 법무 검토로 자동 전환 (AI 심의·재심의 모두). 보고서를 먼저 저장해야 법무 요청이 그 보고서를 가리킬 수 있다
            db.flush()
            submit_to_legal(db, review, run.id, now)

    db.commit()
    return run_view(run)
