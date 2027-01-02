"""Attach proof after the team's existing review and generation paths finish."""

import logging
import os


logger = logging.getLogger(__name__)


def enabled() -> bool:
    return os.environ.get("AGENT_SUGGEST_FINAL_CHECK", "").strip().lower() == "fv18"


def review_proof(job, search, completion: dict) -> dict:
    if not enabled():
        return completion

    from .retrieval_evidence import fact_version
    from .suggestion import add_unverified_notice, final_check_rules

    facts = search.fact_records
    report = completion["report"]
    if facts is not None:
        try:
            checked = add_unverified_notice({"suggestion": {"text": job.text, "rationale": ""}}, facts, job)
            completion.update(verification=checked["verification"], claimRecords=checked["claimRecords"])
            note = checked["suggestion"]["rationale"]
            if final_check_rules(job, job.text, facts):
                note = " ".join(filter(None, (note, "확인 필요 — 문구의 제품 근거를 확인해 주세요.")))     # 증빙 확인만으로 풀리지 않는다
            if note and (use := official_advice(job, facts)):
                note += use
            if note:
                completion["verification"]["states"] = ["DRAFT"]
                report["improvementNote"] = " ".join(filter(None, (report.get("improvementNote"), note)))
            return completion
        except Exception as error:
            logger.warning("후단 제품 사실 확인 실패 error_type=%s", type(error).__name__)
    completion.pop("claimRecords", None)
    completion["verification"] = {"states": ["DRAFT"], "version": fact_version(facts or [])}
    report["improvementNote"] = "확인 필요 — 제품 사실 확인을 마치지 못했습니다."
    return completion


def official_advice(job, facts) -> str:
    """인정 기능성을 줄이거나 바꿔 쓴 문구에 덧붙일 안내."""
    from src.guardrail.official_claim import phrase, quoted
    from src.guardrail.registered import _NEVER

    if job.product_category != "HEALTH_FUNCTIONAL_FOOD" or not _NEVER.search(job.text) or quoted(job.text, facts):
        return ""
    use = list(dict.fromkeys(p for f in facts if (p := phrase(f))))
    return " 기능성은 인정받은 문구를 그대로 써 주세요: " + " / ".join(f"“{p}”" for p in use[:3]) if use else ""


def suggestion_proof(job, facts, completion: dict) -> dict:
    suggestion = completion.get("suggestion") or {}
    if not enabled() or not (suggestion.get("items") or suggestion.get("text")):
        return completion
    from .fixed_review import failure
    from .suggestion import add_unverified_notice

    try:
        if facts is None:
            raise ValueError("product evidence lookup unavailable")
        return add_unverified_notice(completion, facts, job)
    except Exception as error:
        logger.warning("추천 제품 사실 확인 실패 error_type=%s", type(error).__name__)
        return {"schemaVersion": job.schema_version, "reviewId": job.review_id,
                "runStatus": "FAILED", "error": failure("INTERNAL_ERROR")}
