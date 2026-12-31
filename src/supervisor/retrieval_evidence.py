"""검색기(search_evidence)로 근거를 찾아 판정한다.

요청·응답 형식은 벡터 검색 설계서 v0.2 §11(schemaVersion "1.0")이고, search_evidence()는 검색 쪽 어댑터
(src/retrieval/search_evidence.py, 같은 프로세스 함수 호출)다. 이 모듈은 검색기를 import하지 않는다.
워커가 실제 검색 모드에서만 어댑터를 불러와 evaluate_with_search()에 함수로 넘긴다 (CI 백엔드 환경에는 검색 의존성이 없다).

- 요청: 광고 문구 전체를 문장 s1로, 법령·참고 사례를 IN_FORCE 정책과 심의일(한국 시간) 기준으로 찾는다
- 응답 → FixedSearchResult(고정 근거와 같은 내부 형식) → fixed_review.evaluate_search()
- 모델이 인용할 ID: 검색기의 evidenceId는 항상 null이므로 "law:{chunkId}", "case:{chunkId}"로 만든다 (고정 근거와 같은 방식)
- 코드 후보: violation_codes.allowed_codes()로 Agent가 계산. 시행 전·폐지(SCHEDULED·EXPIRED) 근거에는 붙이지 않는다
- 대상별 상태: {"LEGAL_PROVISION": {"status": "FOUND", ...}} → {"LEGAL_PROVISION": "FOUND"}
- 검색기 호출 예외·응답 형식 오류는 SEARCH_FAILED. 검색기가 알려 준 실패 사유는 로그에만 남긴다
"""

import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel

from .declared_facts import declared_facts
from .fixed_review import FixedSearchResult, Judge, _attachments_unsupported, _fail, evaluate_search, law_out_of_force
from .review_jobs import ReviewJob, Text
from .violation_codes import allowed_codes, load_annex1_codes
from src.retrieval.evidence_paths import EvidencePath
from src.retrieval.evidence_hierarchy import EvidenceHierarchy
from src.retrieval.candidate_audit import OptionalCandidateAudit, dump_audit
from src.retrieval.search_snapshot import response_json

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))
SEARCH_TARGETS = ["LEGAL_PROVISION", "REFERENCE_CASE"]
TOP_K = {"LEGAL_PROVISION": 5, "REFERENCE_CASE": 3}
Search = Callable[[dict], Any]  # search_evidence: §11 요청 dict → SearchResult(pydantic) 또는 dict

EvidenceType = Literal["LEGAL_PROVISION", "REFERENCE_CASE", "ALLOWED_PHRASE", "PRODUCT_FACT"]
ID_PREFIX = {"LEGAL_PROVISION": "law", "REFERENCE_CASE": "case", "ALLOWED_PHRASE": "phrase", "PRODUCT_FACT": "fact"}
NOT_APPLICABLE = {"SCHEDULED", "EXPIRED"}


def review_search_payload(response, request: dict) -> dict:
    """Use the original review date for filtering before retry or judgment."""
    payload = response_json(response)
    if payload.get("status") == "FAILED":
        return payload
    if (payload.get("asOfDate") != request["asOfDate"]
            or payload.get("datePolicy", request["datePolicy"]) != request["datePolicy"]):
        raise ValueError("Search response does not match the review date and policy")
    day = date.fromisoformat(request["asOfDate"])
    results = payload.get("results") or []
    eligible = [item for item in results if item.get("evidenceType") != "LEGAL_PROVISION"
                or not law_out_of_force(item.get("temporalStatus"), item.get("effectiveFrom"),
                                       item.get("effectiveTo"), day)]
    if len(eligible) == len(results):
        return payload
    statuses = payload.get("targetStatuses") or {}
    legal = statuses.get("LEGAL_PROVISION") or {}
    if legal.get("status") == "FOUND":
        count = sum(item.get("evidenceType") == "LEGAL_PROVISION" for item in eligible)
        statuses = {**statuses, "LEGAL_PROVISION": {**legal, "count": count,
                    "status": "FOUND" if count else "NO_MATCH"}}
    return {**payload, "results": eligible, "targetStatuses": statuses}


class _Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="ignore")


class RetrievalSource(_Model):
    url: Text | None = None
    path: Text | None = None
    page: int | None = Field(default=None, ge=1)
    span: Text | None = None


class RetrievalResult(_Model):
    evidence_type: EvidenceType
    document_id: Text
    chunk_id: Text
    document_title: Text
    document_version: Text | None = None
    citation: Text | None = None
    quote: Text
    source: RetrievalSource
    effective_from: Text | None = None
    effective_to: Text | None = None
    temporal_status: Literal["IN_FORCE", "SCHEDULED", "EXPIRED", "UNKNOWN"] | None = None
    conditions: list[Text] = Field(default_factory=list)
    applicability: Literal["CANDIDATE", "UNVERIFIED", "CONFIRMED"] | None = None
    fact_text: Text | None = None
    supporting_sources: list[dict] = Field(default_factory=list)
    evidence_paths: list[EvidencePath] = Field(default_factory=list)
    hierarchy: EvidenceHierarchy | None = None


class TargetStatus(_Model):
    status: Literal["FOUND", "NO_MATCH", "FAILED"]
    count: int = Field(ge=0)


class RetrievalResponse(_Model):
    schema_version: Literal["1.0"]
    status: Literal["FOUND", "NO_MATCH", "PARTIAL", "FAILED"]
    as_of_date: date
    target_statuses: dict[EvidenceType, TargetStatus]
    results: list[RetrievalResult]
    candidate_audit: OptionalCandidateAudit = None


def sourced_fact(item):
    # Internal only. Native records sometimes have no documentVersion.
    return {"factText": item.fact_text, "conditions": item.conditions,
            "_source": [item.document_id, item.chunk_id, item.document_version,
                        item.source.model_dump(mode="json"), item.supporting_sources]}

def fact_version(facts):
    import hashlib
    import json
    rows = sorted(json.dumps(f, ensure_ascii=False, sort_keys=True) for f in facts)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()

def matched_fact(job, fact):
    from src.retrieval.product_fact_lookup import canonical_recognition_no, same_ingredient

    if not job.recognition_no or job.product_category != "HEALTH_FUNCTIONAL_FOOD":
        return False
    number = canonical_recognition_no(job.recognition_no)
    numbers = [canonical_recognition_no(c.removeprefix("인정번호 ")) for c in fact.get("conditions", [])
               if c.startswith("인정번호 ")]
    if not number or numbers != [number]:
        return False
    names = [c.removeprefix("원료명 ") for c in fact.get("conditions", []) if c.startswith("원료명 ")]
    return bool(fact.get("factText") and names and all(
        any(same_ingredient(n, i) for i in job.main_ingredients if i) for n in names))


def search_from_retrieval(response: dict, job: ReviewJob, annex1_codes: dict[str, list[str]] | None = None) -> FixedSearchResult:
    """검색기 응답 dict → FixedSearchResult. 형식이 맞지 않으면 pydantic ValidationError."""
    retrieved = RetrievalResponse.model_validate(response)
    codes = load_annex1_codes() if annex1_codes is None else annex1_codes
    results = []
    product_facts = []
    fact_records = []
    for item in retrieved.results:
        if item.evidence_type == "PRODUCT_FACT" and item.applicability != "CONFIRMED":
            continue
        usable = item.evidence_type == "LEGAL_PROVISION" and item.temporal_status not in NOT_APPLICABLE
        if item.evidence_type == "PRODUCT_FACT":
            product_facts.append(item.fact_text or item.quote)
            fact = {"factText": item.fact_text, "conditions": item.conditions}
            if matched_fact(job, fact):
                fact_records.append(sourced_fact(item))
        results.append({
            "resultId": f"{ID_PREFIX[item.evidence_type]}:{item.chunk_id}",
            "evidenceType": item.evidence_type,
            "documentId": item.document_id,
            "chunkId": item.chunk_id,
            "documentTitle": item.document_title,
            "documentVersion": item.document_version,
            "citation": item.citation,
            "quote": item.quote,
            "source": {"url": item.source.url, "path": item.source.path,
                       "page": item.source.page, "span": item.source.span},
            "effectiveFrom": item.effective_from,
            "effectiveTo": item.effective_to,
            "temporalStatus": item.temporal_status,
            "allowedCodes": allowed_codes(item.document_title, item.citation, item.chunk_id, codes) if usable else [],
            "conditions": item.conditions,
            "factText": item.fact_text,
            "supportingSources": item.supporting_sources,
            "evidencePaths": [p.model_dump() for p in item.evidence_paths],
            "hierarchy": item.hierarchy.model_dump() if item.hierarchy else None,
        })
    return FixedSearchResult.model_validate({
        "schemaVersion": "1.0",
        "request": {"title": job.title, "productCategory": job.product_category, "text": job.text},
        "asOfDate": retrieved.as_of_date.isoformat(),
        "productFacts": product_facts,
        "factRecords": fact_records if retrieved.status != "FAILED" and (
            (status := retrieved.target_statuses.get("PRODUCT_FACT")) is None or status.status != "FAILED"
        ) else None,
        "declaredFacts": declared_facts(job),
        "status": retrieved.status,
        "targetStatuses": {target: value.status for target, value in retrieved.target_statuses.items()},
        "results": results,
        "candidateAudit": dump_audit(retrieved.candidate_audit),
    })


def retrieval_request(job: ReviewJob, as_of: date) -> dict:
    """§11 검색 요청. 문장 분리 전이라 광고 문구 전체를 문장 s1로 보낸다 (판정도 s1 하나)."""
    return {
        "schemaVersion": "1.0",
        "requestId": f"{job.run_id}:s1",
        "runId": job.run_id,
        "stage": job.stage,
        "claim": {"sentenceId": "s1", "text": job.text, "context": "", "startOffset": 0, "endOffset": len(job.text)},
        "product": {"title": job.title, "productCategory": job.product_category,
                    "mainIngredients": list(job.main_ingredients),
                    "identifiers": {"recognitionNo": job.recognition_no} if job.recognition_no else None},
        "searchTargets": [*SEARCH_TARGETS, *(["PRODUCT_FACT"] if job.recognition_no and
                            job.product_category == "HEALTH_FUNCTIONAL_FOOD" else [])],
        "filters": {},
        "asOfDate": as_of.isoformat(),
        "datePolicy": "IN_FORCE",
        "topK": {**TOP_K, **({"PRODUCT_FACT": 5} if job.recognition_no and
                              job.product_category == "HEALTH_FUNCTIONAL_FOOD" else {})},
    }


def _progress_judge(judge: Judge, progress, seen: dict) -> Judge:
    """판정 모델 호출 앞뒤로 JUDGING 기록을 남긴다. 모델 출력은 seen["prediction"]에 둔다."""
    def wrapped(job, search):
        seen["started"] = True
        try:
            progress.emit("JUDGING", "STARTED")
        except Exception as exc:  # noqa: BLE001 - 진행 기록은 판정에 영향을 주지 않는다
            logger.warning("progress JUDGING skipped error_type=%s", type(exc).__name__)
        seen["prediction"] = prediction = judge(job, search)
        return prediction
    return wrapped


def _emit_judged(progress, completion: dict, prediction, started: bool) -> None:
    """JUDGED: 성공이면 decision·violationCode·citedIds(chunkId), 실패면 오류 코드."""
    try:
        if completion.get("runStatus") == "SUCCEEDED" and prediction is not None:
            cited = [*dict.fromkeys([*prediction.evidence_ids, *prediction.case_ids])]
            progress.emit("JUDGED", "DONE", data={
                "decision": prediction.decision, "violationCode": prediction.violation_code,
                "citedIds": [result_id.split(":", 1)[-1] for result_id in cited]})
        else:
            code = (completion.get("error") or {}).get("code")
            progress.emit("JUDGED", "FAILED" if started else "SKIPPED",
                          data={"errorCode": code} if code else None)
    except Exception as exc:  # noqa: BLE001 - 진행 기록은 심의 결과에 영향을 주지 않는다
        logger.warning("progress JUDGED skipped error_type=%s", type(exc).__name__)


def _legacy_confirmed_product_facts(job: ReviewJob, search: Search, as_of: date | None = None) -> list[dict]:
    """추천 최종 검사에 쓸 CONFIRMED 제품 사실 {factText, conditions}. 판정과 같은 검색기에 PRODUCT_FACT만 요청한다.

    법령·사례 검색과 LLM 호출이 없다. 건강기능식품에 인정번호가 있고, 사실의 원료명이 이 제품의 주원료와 같을 때만 돌려준다
    (인정번호는 제품이 아니라 원료를 가리키고 접수자가 적는 값이다). 조회 실패·불일치면 빈 목록이라 효능을 허용하지 않는다.
    """
    request = retrieval_request(job, as_of or datetime.now(KST).date())
    if "PRODUCT_FACT" not in request["searchTargets"]:
        return []
    request |= {"searchTargets": ["PRODUCT_FACT"], "topK": {"PRODUCT_FACT": request["topK"]["PRODUCT_FACT"]}}
    ingredients = [*job.main_ingredients, (job.additional_product_info or {}).get("MAIN_INGREDIENT")]
    try:
        from src.retrieval.product_fact_lookup import same_ingredient

        retrieved = RetrievalResponse.model_validate(review_search_payload(search(request), request))
    except Exception as exc:  # noqa: BLE001 - 확인하지 못하면 근거 없음으로 둔다
        logger.warning("제품 사실 확인 실패 runId=%s error_type=%s", job.run_id, type(exc).__name__)
        return []
    facts = []
    for item in retrieved.results:
        if item.evidence_type != "PRODUCT_FACT" or item.applicability != "CONFIRMED" or not item.fact_text:
            continue
        names = [c.removeprefix("원료명 ") for c in item.conditions if c.startswith("원료명 ")]
        if any(same_ingredient(name, ingredient) for name in names for ingredient in ingredients if ingredient):
            facts.append({"factText": item.fact_text, "conditions": item.conditions})
    return facts



def confirmed_product_facts(job: ReviewJob, search: Search, as_of: date | None = None, *, strict=False) -> list[dict]:
    """추천 최종 검사에 쓸 CONFIRMED 제품 사실 {factText, conditions}. 판정과 같은 검색기에 PRODUCT_FACT만 요청한다.

    법령·사례 검색과 LLM 호출이 없다. 건강기능식품에 인정번호가 있고, 사실의 원료명이 이 제품의 주원료와 같을 때만 돌려준다
    (인정번호는 제품이 아니라 원료를 가리키고 접수자가 적는 값이다). 조회 실패·불일치면 빈 목록이라 효능을 허용하지 않는다.
    """
    if not strict:
        return _legacy_confirmed_product_facts(job, search, as_of)
    request = retrieval_request(job, as_of or datetime.now(KST).date())
    if "PRODUCT_FACT" not in request["searchTargets"]:
        return []
    request |= {"searchTargets": ["PRODUCT_FACT"], "topK": {"PRODUCT_FACT": request["topK"]["PRODUCT_FACT"]}}
    try:
        retrieved = RetrievalResponse.model_validate(review_search_payload(search(request), request))
        status = retrieved.target_statuses.get("PRODUCT_FACT")
        if retrieved.status == "FAILED" or not status or status.status == "FAILED":
            raise ValueError("PRODUCT_FACT lookup failed")
        if status.status == "NO_MATCH":
            return []
    except Exception as exc:  # noqa: BLE001 - 확인하지 못하면 근거 없음으로 둔다
        logger.warning("제품 사실 확인 실패 runId=%s error_type=%s", job.run_id, type(exc).__name__)
        if strict:
            raise
        return []
    facts = []
    for item in retrieved.results:
        if item.evidence_type != "PRODUCT_FACT" or item.applicability != "CONFIRMED" or not item.fact_text:
            continue
        fact = {"factText": item.fact_text, "conditions": item.conditions}
        if matched_fact(job, fact):
            facts.append(sourced_fact(item) if strict else fact)
    return facts


def evaluate_with_search(job: ReviewJob, search: Search, judge: Judge, as_of: date | None = None,
                         supplement: Callable[[ReviewJob, dict, dict], dict] | None = None,
                         on_progress=None) -> dict:
    """검색기로 근거를 찾아 판정하고 완료 통지 본문을 만든다. as_of를 주지 않으면 오늘(한국 시간).

    supplement(실험 옵션, 기본 None)를 주면 최초 검색 응답을 받은 뒤 근거 부족 규칙을 판단해 보완 검색 결과를 병합한 응답으로
    바꾼다 (src/supervisor/experiment_options.R3bSupplement). 주지 않으면 이전과 같은 동작이다.

    on_progress(진행 기록 받는 곳, 보통 ProgressSink)를 주면 검색기에 넘기고 판정 기록(JUDGING·JUDGED)도 남긴다.
    """
    if on_progress is None:
        return _evaluate_with_search(job, search, judge, as_of, supplement)
    seen: dict = {}
    completion = _evaluate_with_search(job, search, _progress_judge(judge, on_progress, seen), as_of, supplement,
                                       on_progress)
    _emit_judged(on_progress, completion, seen.get("prediction"), seen.get("started", False))
    return completion


def _evaluate_with_search(job, search, judge, as_of, supplement, on_progress=None) -> dict:
    if failed := _attachments_unsupported(job):
        return failed
    request = retrieval_request(job, as_of or datetime.now(KST).date())
    try:
        response = search(request, on_progress=on_progress) if on_progress is not None else search(request)
        payload = review_search_payload(response, request)
        if supplement is not None:
            payload = review_search_payload(supplement(job, request, payload), request)
        evidence = search_from_retrieval(payload, job)
    except ValidationError as exc:
        return _fail(job, "SEARCH_FAILED", f"검색기 응답이 §11 형식과 다름 (오류 {exc.error_count()}개)")
    except Exception as exc:  # noqa: BLE001 - 어댑터 밖 예외도 심의 실패로 알린다
        return _fail(job, "SEARCH_FAILED", f"검색기 호출 실패: {type(exc).__name__}")
    if payload.get("failure"):
        logger.warning("검색기가 실패 상태를 반환했습니다 runId=%s", job.run_id)
    return evaluate_search(job, evidence, judge)
