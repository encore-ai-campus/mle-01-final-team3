"""본문 청크에 딸린 그림 표를 검색 근거에 함께 붙이기 (2026-12-22 합의서 3.2절).

과징금 고시 본문의 표는 원문에서 그림이라 본문 청크에는 <img> 표시만 있다. 표 내용은
`<본문 청크 ID>:F00N` 청크(table_role=figure)로 따로 두고 검색 색인에서는 뺀다
(src/retrieval/corpus.py NOT_INDEXED_TABLE_ROLES). 숫자만 있는 표가 "흡수율 140%" 같은
광고 문구에 숫자 겹침으로 걸리지 않게 하려는 것이다.

SEARCH_ATTACH_FIGURES=1 이면 본문 청크가 근거로 뽑혔을 때 그 바로 뒤에 딸린 표를 근거로
덧붙인다. 표 근거의 supportingSources 에는 본문 청크를 적어 어느 본문의 표인지 남긴다.
설정하지 않으면(기본) 꺼져 있고 검색 결과는 예전과 같다.
"""
from __future__ import annotations

import os
from collections.abc import Iterable, Mapping

from src.retrieval.evidence_contract import Evidence, Source, SupportingSource

FIGURE_ROLE = "figure"


def enabled(env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return env.get("SEARCH_ATTACH_FIGURES", "").strip() == "1"


def figure_index(chunks: Iterable[dict]) -> dict[str, list[dict]]:
    """본문 청크 ID → 딸린 그림 표 청크(본문 안 위치 순서)."""
    out: dict[str, list[dict]] = {}
    for chunk in chunks:
        if chunk.get("table_role") == FIGURE_ROLE and chunk.get("parent_id"):
            out.setdefault(chunk["parent_id"], []).append(chunk)
    for figures in out.values():
        figures.sort(key=lambda c: (c.get("figure_offset_in_parent") or 0, c["chunk_id"]))
    return out


def figure_evidence(parent: Evidence, figure: dict) -> Evidence:
    text = figure["text"]
    return parent.model_copy(update={
        "chunkId": figure["chunk_id"],
        "citation": None,
        "quote": text, "quoteStartOffset": 0, "quoteEndOffset": len(text),
        "source": Source(url=parent.source.url, path=figure["source_path"],
                         page=figure.get("source_page"), span=figure.get("source_span")),
        "conditions": [*parent.conditions, f"본문 {parent.chunkId}에 딸린 표"],
        "supportingSources": [SupportingSource(documentId=parent.documentId, chunkId=parent.chunkId,
                                               source=parent.source)],
        "evidencePaths": [], "hierarchy": None, "factText": None,
    })


def attach(items: list[Evidence], figures: Mapping[str, list[dict]]) -> list[Evidence]:
    """각 근거 바로 뒤에 딸린 표를 넣는다. 이미 근거에 있는 표는 다시 넣지 않는다."""
    if not figures:
        return items
    seen = {item.chunkId for item in items}
    out: list[Evidence] = []
    for item in items:
        out.append(item)
        for figure in figures.get(item.chunkId, ()):
            if figure["chunk_id"] not in seen:
                seen.add(figure["chunk_id"])
                out.append(figure_evidence(item, figure))
    return out
