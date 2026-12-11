"""Request-scoped observation of candidate exclusions. Never changes rankings."""
from collections import Counter
import math
import logging
from typing import Literal

from pydantic import BaseModel, Field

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


class CandidateAuditCollector:
    def __init__(self, request_id=None, limit=500):
        self.request_id, self.limit = request_id, limit
        self._events = {}

    def record(self, chunk_id, target, stage, reason, *, hit=None, source="original", origin=None,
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
        self._events.setdefault(key, RejectedCandidate(chunkId=chunk_id,target=target,stage=stage,
            reasonCode=reason,source=source,requestId=self.request_id,rank=rank,score=score,
            scoreType=score_type,originChunkId=origin))

    def removed(self, before, after, target, stage, reason, source="original"):
        kept = {h.chunk_id for h in after}
        for hit in before:
            if hit.chunk_id not in kept:
                self.record(hit.chunk_id,target,stage,reason,hit=hit,source=source)

    def finish(self, returned):
        events = [event.model_copy(update={"returned":(event.target,event.chunkId) in returned})
                  for event in self._events.values()]
        return CandidateAudit(rejectedCandidates=events[:self.limit],totalRejected=len(events),
            truncated=len(events)>self.limit,reasonCounts=dict(Counter(e.reasonCode for e in events)))
