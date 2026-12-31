"""Request-scoped observation of candidate exclusions. Never changes rankings."""
from collections import Counter
import math
import logging
from typing import Annotated, Literal

import json
from pydantic import BaseModel, Field, PlainSerializer, PlainValidator, model_validator
from fvsrc.retrieval.audit_safety import optional_audit

AuditStage = Literal["LEGAL_GUARD", "NARROWING", "FINAL_SELECTION", "GRAPH_EXPANSION", "SOURCE_VERIFICATION"]
RejectionReason = Literal["R012_CONDITION_NOT_MET", "PRODUCT_CONFLICT", "JUDGMENT_NARROWING",
    "SELECTION_NOT_RETAINED", "DUPLICATE", "CHUNK_NOT_FOUND", "ORIGIN_NOT_SELECTED",
    "OUT_OF_SCOPE", "CHUNK_TYPE_FILTERED", "DATE_POLICY_EXCLUDED", "SOURCE_UNVERIFIABLE", "GRAPH_CANDIDATE_ERROR"]


class RejectedCandidate(BaseModel):
    chunkId: str = Field(min_length=1)
    target: Literal["LEGAL_PROVISION", "REFERENCE_CASE"]
    stage: AuditStage
    reasonCode: RejectionReason
    source: Literal["original", "judgment", "graph"]
    requestId: str | None = None
    rank: int | None = Field(default=None, ge=1)
    score: float | None = Field(default=None, allow_inf_nan=False)
    scoreType: Literal["RETRIEVAL", "RRF", "INHERITED", "NOT_SCORED"]
    originChunkId: str | None = None
    returned: bool = False


class CandidateAudit(BaseModel):
    rejectedCandidates: list[RejectedCandidate] = Field(default_factory=list, max_length=500)
    totalRejected: int = Field(default=0, ge=0)
    truncated: bool = False
    reasonCounts: dict[str, int] = Field(default_factory=dict)
    coverage: Literal["RETRIEVED_AND_GRAPH_CANDIDATES"] = "RETRIEVED_AND_GRAPH_CANDIDATES"

    @model_validator(mode="after")
    def _counts(self):
        if (self.totalRejected < len(self.rejectedCandidates) or sum(self.reasonCounts.values()) != self.totalRejected
                or (not self.truncated and self.totalRejected != len(self.rejectedCandidates))):
            raise ValueError("candidate audit counts do not match")
        for candidate in self.rejectedCandidates:
            if (candidate.score is None) != (candidate.scoreType == "NOT_SCORED"):
                raise ValueError("candidate score type does not match score")
        return self


@optional_audit
def validate_audit(value):
    if value is None:
        return None
    # Revalidate even instances: mutation/model_copy must not bypass the boundary.
    raw = value.model_dump(mode="json") if isinstance(value,CandidateAudit) else value
    result = CandidateAudit.model_validate(raw)
    json.dumps(result.model_dump(mode="json"),allow_nan=False)
    return result


@optional_audit
def dump_audit(value):
    validated = validate_audit(value)
    if validated is None:
        return None
    payload = validated.model_dump(mode="json")
    json.dumps(payload,allow_nan=False)
    return payload


OptionalCandidateAudit = Annotated[CandidateAudit | None, PlainValidator(validate_audit), PlainSerializer(dump_audit)]


class CandidateAuditCollector:
    def __init__(self, request_id=None, limit=500, listener=None):
        self.request_id, self.limit = request_id, limit
        self._events = {}
        # listener(RejectedCandidate): 새 탈락 기록이 생길 때마다 불린다 (실시간 진행 기록). 오류는 기록만 건너뛴다.
        self.listener = listener

    @optional_audit
    def record(self, *args, **kwargs):
        return self._record(*args, **kwargs)

    def _record(self, chunk_id, target, stage, reason, *, hit=None, source="original", origin=None,
               inherited_score=None):
        if not isinstance(chunk_id,str) or not chunk_id.strip():
            logging.getLogger(__name__).warning("candidate audit skipped: missing chunk ID",extra={"reason_code":reason})
            return
        rank = getattr(hit, "rank", None)
        score = getattr(hit, "score", inherited_score)
        if getattr(hit,"score_kind",None) == "NOT_SCORED":
            rank, score = None, None
        if not isinstance(rank, int) or isinstance(rank, bool) or rank < 1:
            rank = None
        try:
            score = float(score) if score is not None else None
        except (ValueError, TypeError):
            score = None
        if score is not None and not math.isfinite(score):
            score = None
        score_type = ("NOT_SCORED" if score is None else "INHERITED" if hit is None
                      else "RRF" if getattr(hit, "components", None) else "RETRIEVAL")
        key = (chunk_id,target,stage,reason,source,origin)
        if key in self._events:
            return
        event = self._events[key] = RejectedCandidate(chunkId=chunk_id,target=target,stage=stage,
            reasonCode=reason,source=source,requestId=self.request_id,rank=rank,score=score,
            scoreType=score_type,originChunkId=origin)
        if self.listener is not None:
            self.listener(event)

    @optional_audit
    def removed(self, *args, **kwargs):
        return self._removed(*args, **kwargs)

    def _removed(self, before, after, target, stage, reason, source="original"):
        kept = {h.chunk_id for h in after}
        for hit in before:
            if hit.chunk_id not in kept:
                self.record(hit.chunk_id,target,stage,reason,hit=hit,source=source)

    @optional_audit
    def finish(self, returned):
        return self._finish(returned)

    def _finish(self, returned):
        events = [event.model_copy(update={"returned":(event.target,event.chunkId) in returned})
                  for event in self._events.values()]
        return CandidateAudit(rejectedCandidates=events[:self.limit],totalRejected=len(events),
            truncated=len(events)>self.limit,reasonCounts=dict(Counter(e.reasonCode for e in events)))
