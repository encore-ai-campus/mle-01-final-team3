"""본문 그림 표: 검색 색인에서 빼고 본문 근거 뒤에 붙인다 (2026-12-22 합의서 3.2절)."""
import json

from src.data_chunking import chunk_store as CS
from src.retrieval import figure_attachments as F
from src.retrieval.corpus import load_index_chunks
from src.retrieval.evidence_contract import Evidence

DOC = "DOC_표시·광고의 공정화에 관한 법"
PARENT = f"{DOC}:SEC006"


def chunk(cid, text, **extra):
    return {"document_id": DOC, "chunk_id": cid, "parent_id": None, "chunk_type": "guide", "text": text,
            "source_path": "law.json", "source_page": None, "source_span": "s", **extra}


def figure(n, offset):
    return chunk(f"{PARENT}:F{n:03d}", f"표 {n}", parent_id=PARENT, chunk_type="table",
                 table_role="figure", figure_offset_in_parent=offset, source_span=f"그림 {n}")


def evidence(cid, text="본문"):
    return Evidence(evidenceType="LEGAL_PROVISION", documentId=DOC, chunkId=cid, documentTitle="과징금 고시",
                    documentVersion=None, citation="Ⅳ", quote=text, quoteStartOffset=0, quoteEndOffset=len(text),
                    source={"path": "law.json", "url": None, "page": None, "span": "Ⅳ"},
                    effectiveFrom=None, effectiveTo=None, temporalStatus="UNKNOWN", applicability="UNVERIFIED",
                    conditions=["유효 여부 미확인"], score={"retrieval": 0.5, "rerank": None})


def test_enabled_only_when_set_to_one():
    assert F.enabled({}) is False
    assert F.enabled({"SEARCH_ATTACH_FIGURES": "0"}) is False
    assert F.enabled({"SEARCH_ATTACH_FIGURES": "1"}) is True


def test_figure_index_orders_by_position_in_parent():
    index = F.figure_index([figure(2, 300), chunk(PARENT, "본문"), figure(1, 100)])
    assert [c["chunk_id"] for c in index[PARENT]] == [f"{PARENT}:F001", f"{PARENT}:F002"]


def test_attach_puts_figures_right_after_parent_and_links_back():
    index = F.figure_index([figure(1, 100), figure(2, 300)])
    other = evidence(f"{DOC}:SEC001")
    out = F.attach([evidence(PARENT), other], index)
    assert [e.chunkId for e in out] == [PARENT, f"{PARENT}:F001", f"{PARENT}:F002", other.chunkId]
    table = out[1]
    assert table.quote == "표 1" and table.quoteEndOffset == 3 and table.citation is None
    assert table.source.span == "그림 1"
    assert table.supportingSources[0].chunkId == PARENT
    assert table.conditions[-1] == f"본문 {PARENT}에 딸린 표"
    assert table.score.retrieval == 0.5


def test_attach_skips_figure_already_in_results():
    index = F.figure_index([figure(1, 100)])
    out = F.attach([evidence(f"{PARENT}:F001", "표 1"), evidence(PARENT)], index)
    assert [e.chunkId for e in out] == [f"{PARENT}:F001", PARENT]


def test_attach_without_figures_returns_items_unchanged():
    items = [evidence(PARENT)]
    assert F.attach(items, {}) is items


def test_figure_chunks_are_not_indexed(tmp_path):
    path = tmp_path / "chunks.jsonl"
    rows = [chunk(PARENT, "본문"), figure(1, 100),
            chunk(f"{DOC}:B001", "별표 전체", chunk_type="table", table_role="parent")]
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    assert [c["chunk_id"] for c in load_index_chunks(path)] == [PARENT]
    assert CS.NOT_INDEXED_TABLE_ROLES == {"parent", "figure"}
