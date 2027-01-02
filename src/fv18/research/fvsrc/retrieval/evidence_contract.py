"""Schema 1.0 Python boundary models for the final evidence search contract."""
from __future__ import annotations

from fvsrc.retrieval.evidence_paths import EvidencePath
from fvsrc.retrieval.evidence_hierarchy import EvidenceHierarchy
from fvsrc.retrieval.candidate_audit import OptionalCandidateAudit

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from fvsrc.retrieval.document_status import parse_date

Target = Literal["LEGAL_PROVISION", "ALLOWED_PHRASE", "PRODUCT_FACT", "REFERENCE_CASE"]
TARGETS = ("LEGAL_PROVISION", "ALLOWED_PHRASE", "PRODUCT_FACT", "REFERENCE_CASE")
DatePolicy = Literal["IN_FORCE", "FUTURE_PRECHECK"]
Status = Literal["FOUND", "NO_MATCH", "PARTIAL", "FAILED"]
Text = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
PositiveInt = Annotated[int, Field(gt=0)]
Offset = Annotated[int, Field(ge=0)]


class ContractModel(BaseModel):
    # Wire names are deliberately the contract's camelCase names. Never strip
    # or normalize text: quote and claim offsets refer to original code points.
    model_config = ConfigDict(strict=True, extra="forbid", revalidate_instances="always")


class Claim(ContractModel):
    sentenceId: Text
    text: Text
    context: str
    startOffset: Offset
    endOffset: Offset

    @model_validator(mode="after")
    def check_offsets(self):
        if self.endOffset - self.startOffset != len(self.text):
            raise ValueError("claim offsets must span the original text in Unicode code points")
        return self


class Product(ContractModel):
    title: Text
    productCategory: Literal["HEALTH_FUNCTIONAL_FOOD", "GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"]
    mainIngredients: list[Text]
    identifiers: dict[str, Text | None] | None


class SearchRequest(ContractModel):
    schemaVersion: Literal["1.0"]
    requestId: Text
    runId: Text
    stage: Literal["AI_SCREENING", "RA_SUGGEST", "RA_RECHECK"]
    claim: Claim
    product: Product
    searchTargets: list[Target] = Field(min_length=1)
    filters: dict[str, Any] = Field(default_factory=dict)
    asOfDate: str
    datePolicy: DatePolicy
    topK: dict[Target, PositiveInt]
    indexVersion: Text | None = None

    @field_validator("asOfDate")
    @classmethod
    def check_date(cls, value):
        parse_date(value)
        return value

    @model_validator(mode="after")
    def check_targets(self):
        if len(set(self.searchTargets)) != len(self.searchTargets):
            raise ValueError("searchTargets cannot contain duplicates")
        if set(self.topK) != set(self.searchTargets):
            raise ValueError("topK must contain exactly the requested targets")
        return self


class SearchError(ContractModel):
    code: Text
    message: Text
    retryable: bool


class TargetFailure(SearchError):
    target: Target | None


class Failure(ContractModel):
    code: Text
    failures: list[TargetFailure] = Field(min_length=1)


class TargetStatus(ContractModel):
    status: Literal["FOUND", "NO_MATCH", "FAILED"]
    count: Offset
    failure: SearchError | None


class Source(ContractModel):
    url: str | None
    path: Text
    page: Offset | None
    span: Text | None


class SupportingSource(ContractModel):
    documentId: Text
    chunkId: Text
    source: Source


class Score(ContractModel):
    retrieval: float = Field(allow_inf_nan=False)
    rerank: float | None = Field(default=None, allow_inf_nan=False)


class Evidence(ContractModel):
    evidenceId: None = None
    evidenceType: Target
    documentId: Text
    chunkId: Text
    documentTitle: Text
    documentVersion: Text | None
    citation: Text | None
    quote: Text
    quoteStartOffset: Offset
    quoteEndOffset: Offset
    source: Source
    effectiveFrom: str | None
    effectiveTo: str | None
    temporalStatus: Literal["IN_FORCE", "SCHEDULED", "EXPIRED", "UNKNOWN"]
    applicability: Literal["CANDIDATE", "UNVERIFIED", "CONFIRMED"]
    conditions: list[str]
    score: Score
    factText: str | None = None
    supportingSources: list[SupportingSource] = Field(default_factory=list)
    evidencePaths: list["EvidencePath"] = Field(default_factory=list)
    hierarchy: EvidenceHierarchy | None = None


class SearchResult(ContractModel):
    schemaVersion: Literal["1.0"] = "1.0"
    requestId: str | None
    sentenceId: str | None
    status: Status
    asOfDate: str | None
    datePolicy: DatePolicy | None
    indexVersion: str | None
    targetStatuses: dict[str, TargetStatus]
    results: list[Evidence]
    failure: Failure | None
    candidateAudit: OptionalCandidateAudit = None
