"""작업(ReviewJob)에 입력 가드레일을 적용한다 (가드레일 협의 ②·⑥).

- BLOCK: 판정·추천을 하지 않고 UNSAFE_INPUT으로 실패 통지한다.
- NEUTRALIZE: 지시를 뺀 사본으로 바꾼 작업을 돌려준다. 검색·판정·추천은 이 사본을 쓰고, 화면의 심의 문구는 백엔드가 원문으로 채운다.
  지시를 빼고 남은 광고가 없으면 BLOCK과 같이 처리한다.
- RA_SUGGEST는 추천 모델이 읽는 원문(job.text)과 직전 심의 문구(baseReport.reviewedText)를 모두 본다.
- 로그에는 원문 없이 runId·단계·처리·규칙·뺀 글자 수만 남긴다.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable

from src.guardrail import trace as guardrail_trace
from src.guardrail.input_rail import RailResult

from .fixed_review import failure
from .review_jobs import ReviewJob

logger = logging.getLogger(__name__)
InputRail = Callable[[str], RailResult]


def _check(job: ReviewJob, field: str, rail: InputRail, text: str) -> RailResult:
    """레일을 돌리고 로그와 Langfuse 이력(원문 없이)을 남긴다."""
    started = time.perf_counter()
    result = rail(text)
    seconds = round(time.perf_counter() - started, 4)
    guardrail_trace.record("guardrail.input", {**result.log_fields(), "field": field, "stage": job.stage,
                                               "seconds": seconds, "chars": len(text)},
                           level="DEFAULT" if result.action == "PASS" else "WARNING")
    _log(job, field, result)
    return result


def _log(job: ReviewJob, field: str, result: RailResult) -> None:
    if result.action == "PASS":
        return
    fields = result.log_fields()
    logger.info("가드레일 입력 runId=%s stage=%s field=%s action=%s rules=%s removedChars=%d source=%s",
                job.run_id, job.stage, field, fields["action"], ",".join(fields["rules"]),
                fields["removedChars"], fields["source"])


def _blocked(job: ReviewJob, reason: str) -> dict:
    logger.warning("심의 실패 runId=%s code=UNSAFE_INPUT 원인=%s", job.run_id, reason)
    return {"schemaVersion": job.schema_version, "reviewId": job.review_id, "runStatus": "FAILED",
            "error": failure("UNSAFE_INPUT")}


def guard_job(job: ReviewJob, rail: InputRail) -> tuple[ReviewJob, dict | None]:
    """(판정·추천에 쓸 작업, 차단이면 실패 통지 본문 아니면 None)."""
    guardrail_trace.set_attributes(stage=job.stage, reviewId=job.review_id)
    result = _check(job, "text", rail, job.text)
    if result.action == "BLOCK":
        return job, _blocked(job, f"입력 차단 rules={','.join(result.rules)}")
    if result.action == "NEUTRALIZE":
        if not result.text.strip():
            return job, _blocked(job, "지시를 빼고 남은 광고 문구가 없음")
        job = job.model_copy(update={"text": result.text})

    base = job.base_report
    if job.stage == "RA_SUGGEST" and isinstance(base, dict) and isinstance(base.get("reviewedText"), str):
        reviewed = _check(job, "baseReport.reviewedText", rail, base["reviewedText"])
        if reviewed.action == "BLOCK":
            return job, _blocked(job, f"직전 심의 문구 차단 rules={','.join(reviewed.rules)}")
        if reviewed.action == "NEUTRALIZE" and reviewed.text.strip():
            job = job.model_copy(update={"base_report": {**base, "reviewedText": reviewed.text}})
    return job, None
