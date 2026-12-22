"""페이지 경계에서 끊긴 문장의 이웃 청크를 검색 근거에 함께 붙이기 (청킹 규칙 합의서 3절).

PDF 쪽 기반 청크는 한 쪽을 넘지 않게 나누므로 쪽 끝 문장이 다음 쪽 첫 청크에서 끝날 수 있다.
후보 생성 단계(scripts/mark_continued_chunks_20261222.py)가 그런 두 청크에 continues_to(앞 청크)와
continued_from(뒤 청크)을 남긴다.

SEARCH_ATTACH_CONTINUATION=1 이면 그런 청크가 근거로 뽑혔을 때 이어지는 이웃 청크를 바로 뒤에
근거로 덧붙인다. 이웃 근거의 supportingSources 에는 뽑힌 청크를 적어 어느 근거에서 이어지는지 남긴다.
설정하지 않으면(기본) 꺼져 있고 검색 결과는 예전과 같다. 운영 청크에는 이 정보가 없어 켜도 달라지지 않는다.
"""
from __future__ import annotations

import os
from collections.abc import Mapping

from src.retrieval.evidence_contract import Evidence, Source, SupportingSource


def enabled(env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return env.get("SEARCH_ATTACH_CONTINUATION", "").strip() == "1"


def neighbour_evidence(hit: Evidence, neighbour: dict, *, before: bool) -> Evidence:
    text = neighbour["text"]
    note = (f"근거 {hit.chunkId}의 문장이 시작되는 앞 쪽 청크" if before
            else f"근거 {hit.chunkId}의 문장이 이어지는 다음 쪽 청크")
    return hit.model_copy(update={
        "chunkId": neighbour["chunk_id"],
        "citation": None,
        "quote": text, "quoteStartOffset": 0, "quoteEndOffset": len(text),
        "source": Source(url=hit.source.url, path=neighbour["source_path"],
                         page=neighbour.get("source_page"), span=neighbour.get("source_span")),
        "conditions": [*hit.conditions, note],
        "supportingSources": [SupportingSource(documentId=hit.documentId, chunkId=hit.chunkId,
                                               source=hit.source)],
        "evidencePaths": [], "hierarchy": None, "factText": None,
    })


def attach(items: list[Evidence], chunks: Mapping[str, dict]) -> list[Evidence]:
    """각 근거 바로 뒤에 이어지는 이웃 청크(앞 쪽, 다음 쪽 순)를 넣는다. 이미 있는 청크는 다시 넣지 않는다."""
    seen = {item.chunkId for item in items}
    out: list[Evidence] = []
    for item in items:
        out.append(item)
        chunk = chunks.get(item.chunkId) or {}
        for key, before in (("continued_from", True), ("continues_to", False)):
            neighbour = chunks.get(chunk.get(key) or "")
            if neighbour and neighbour["chunk_id"] not in seen:
                seen.add(neighbour["chunk_id"])
                out.append(neighbour_evidence(item, neighbour, before=before))
    return out
