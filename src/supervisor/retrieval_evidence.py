"""검색기 응답을 Agent 판정 입력으로 바꾼다.

응답 형식은 벡터 검색 설계서 v0.2 §11(schemaVersion "1.0")을 따른다. 응답을 만드는 search_evidence() 어댑터는
검색 쪽이 만들고, Agent는 받은 응답을 이 모듈로 FixedSearchResult(고정 근거와 같은 내부 형식)로 바꿔
fixed_review.evaluate_search()에 넘긴다.

- 모델이 인용할 ID: 검색기의 evidenceId는 항상 null이므로 "law:{chunkId}", "case:{chunkId}"로 만든다 (고정 근거와 같은 방식)
- 코드 후보: violation_codes.allowed_codes()로 Agent가 계산. 시행 전·폐지(SCHEDULED·EXPIRED) 근거에는 붙이지 않는다
- 대상별 상태: {"LEGAL_PROVISION": {"status": "FOUND", ...}} → {"LEGAL_PROVISION": "FOUND"}
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from .fixed_review import FixedSearchResult
from .review_jobs import ReviewJob, Text
from .violation_codes import allowed_codes, load_annex1_codes

EvidenceType = Literal["LEGAL_PROVISION", "REFERENCE_CASE", "ALLOWED_PHRASE", "PRODUCT_FACT"]
ID_PREFIX = {"LEGAL_PROVISION": "law", "REFERENCE_CASE": "case", "ALLOWED_PHRASE": "phrase", "PRODUCT_FACT": "fact"}
NOT_APPLICABLE = {"SCHEDULED", "EXPIRED"}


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
    temporal_status: Literal["IN_FORCE", "SCHEDULED", "EXPIRED", "UNKNOWN"] | None = None
    conditions: list[Text] = Field(default_factory=list)


class TargetStatus(_Model):
    status: Literal["FOUND", "NO_MATCH", "FAILED"]
    count: int = Field(ge=0)


class RetrievalResponse(_Model):
    schema_version: Literal["1.0"]
    status: Literal["FOUND", "NO_MATCH", "PARTIAL", "FAILED"]
    as_of_date: date
    target_statuses: dict[EvidenceType, TargetStatus]
    results: list[RetrievalResult]


def search_from_retrieval(response: dict, job: ReviewJob, annex1_codes: dict[str, list[str]] | None = None) -> FixedSearchResult:
    """검색기 응답 dict → FixedSearchResult. 형식이 맞지 않으면 pydantic ValidationError."""
    retrieved = RetrievalResponse.model_validate(response)
    codes = load_annex1_codes() if annex1_codes is None else annex1_codes
    results = []
    for item in retrieved.results:
        usable = item.evidence_type == "LEGAL_PROVISION" and item.temporal_status not in NOT_APPLICABLE
        results.append({
            "resultId": f"{ID_PREFIX[item.evidence_type]}:{item.chunk_id}",
            "evidenceType": item.evidence_type,
            "documentId": item.document_id,
            "chunkId": item.chunk_id,
            "documentTitle": item.document_title,
            "documentVersion": item.document_version,
            "citation": item.citation,
            "quote": item.quote,
            "source": {"url": item.source.url, "page": item.source.page, "span": item.source.span},
            "effectiveFrom": item.effective_from,
            "allowedCodes": allowed_codes(item.document_title, item.citation, item.chunk_id, codes) if usable else [],
            "conditions": item.conditions,
        })
    return FixedSearchResult.model_validate({
        "schemaVersion": "1.0",
        "request": {"title": job.title, "productCategory": job.product_category, "text": job.text},
        "asOfDate": retrieved.as_of_date.isoformat(),
        "productFacts": [],
        "status": retrieved.status,
        "targetStatuses": {target: value.status for target, value in retrieved.target_statuses.items()},
        "results": results,
    })
