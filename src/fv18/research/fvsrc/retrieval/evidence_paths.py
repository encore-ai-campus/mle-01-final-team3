"""Observed retrieval routes, never model-generated reasoning."""
from typing import Literal

from pydantic import BaseModel, Field


class PathStep(BaseModel):
    kind: Literal["SEARCH", "CHUNK", "RELATION", "VIOLATION_TYPE"]
    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    fromId: str | None = None
    toId: str | None = None
    direction: Literal["OUTGOING", "INCOMING"] | None = None
    nodeType: Literal["LEGAL_PROVISION", "VIOLATION_TYPE", "CHUNK"] | None = None
    code: str | None = None
    ruleVersion: str | None = None


class EvidencePath(BaseModel):
    originChunkId: str = Field(min_length=1)
    targetChunkId: str = Field(min_length=1)
    steps: list[PathStep] = Field(min_length=2, max_length=12)


def seed_path(hit, title, citation, node_type="LEGAL_PROVISION"):
    methods = hit.retrieval_methods or tuple((hit.components or {}).keys()) or ("structural",)
    label = " + ".join({"bm25": "BM25", "dense": "벡터 검색",
                        "neo4j-vector-cypher": "Neo4j 벡터 검색", "structural": "구조·규칙 조회"}.get(m, m) for m in methods)
    return EvidencePath(originChunkId=hit.chunk_id, targetChunkId=hit.chunk_id, steps=[
        PathStep(kind="SEARCH", id="+".join(methods), label=label),
        PathStep(kind="CHUNK", id=hit.chunk_id, nodeType=node_type, label=f"{title} {citation or ''}".strip())])


def pair_path(origin, target, code, name=None, rule_version=None):
    start = origin.evidencePaths[0] if origin.evidencePaths else None
    steps = list(start.steps) if start else [PathStep(kind="CHUNK", id=origin.chunkId,
                                                   label=origin.citation or origin.documentTitle)]
    return EvidencePath(originChunkId=start.originChunkId if start else origin.chunkId,
                        targetChunkId=target.chunkId, steps=[*steps,
        PathStep(kind="RELATION", id="DEFINED_BY", label="← 정의 조항",
                 fromId=code, toId=origin.chunkId, direction="INCOMING"),
        PathStep(kind="VIOLATION_TYPE", id=code, code=code, ruleVersion=rule_version,
                 nodeType="VIOLATION_TYPE", label=f"위반 유형 {code}" + (f" · {name}" if name else "")),
        PathStep(kind="RELATION", id="DEFINED_BY", label="정의 조항 →",
                 fromId=code, toId=target.chunkId, direction="OUTGOING"),
        PathStep(kind="CHUNK", id=target.chunkId, nodeType="LEGAL_PROVISION",
                 label=f"{target.documentTitle} {target.citation or ''}".strip())])


def reference_path(origin, target, citation=""):
    """3홉 경로: 찾은 조항 —REFERENCES→ 인용 조항. origin의 기존 경로(2홉까지)를 이어 붙인다.

    citation에는 인용 표기(예: '제2조 각 호')가 들어간다. 모델이 쓰는 문장이 아니라 그래프에서 관측한 관계다.
    """
    start = origin.evidencePaths[0] if origin.evidencePaths else None
    steps = list(start.steps) if start else [PathStep(kind="CHUNK", id=origin.chunkId,
                                                   label=origin.citation or origin.documentTitle)]
    return EvidencePath(originChunkId=start.originChunkId if start else origin.chunkId,
                        targetChunkId=target.chunkId, steps=[*steps,
        PathStep(kind="RELATION", id="REFERENCES", label="인용 조항 →" + (f" ({citation})" if citation else ""),
                 fromId=origin.chunkId, toId=target.chunkId, direction="OUTGOING"),
        PathStep(kind="CHUNK", id=target.chunkId, nodeType="LEGAL_PROVISION",
                 label=f"{target.documentTitle} {target.citation or ''}".strip())])
