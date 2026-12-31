"""topK 위에 덧붙인 필수 근거는 남기고, 판 중복으로 모자란 만큼만 topK까지 채운다."""
from types import SimpleNamespace

from src.retrieval.evidence_contract import Evidence
from src.retrieval.search_evidence import EvidenceSearchService

EDITION_A, EDITION_B = "5840bab5b8cfa0a8", "459be586daf265c7"


def evidence(chunk_id, text):
    return Evidence(evidenceType="LEGAL_PROVISION", documentId=chunk_id.split(":")[0], chunkId=chunk_id,
        documentTitle="식품등의 표시기준", documentVersion=None, citation=None, quote=text,
        quoteStartOffset=0, quoteEndOffset=len(text), source={"path": "x", "url": None, "page": 1, "span": None},
        effectiveFrom="2026-01-01", effectiveTo=None, temporalStatus="IN_FORCE", applicability="UNVERIFIED",
        conditions=[], score={"retrieval": 1.0, "rerank": None})


def search(results_by_k, top_k):
    """_search_target만 대신해 검색 결과 조립 부분을 실제 코드로 돌린다."""
    service = EvidenceSearchService.__new__(EvidenceSearchService)
    service.attach_figures = service.attach_continuation = False
    service.graph = None
    calls = []

    def search_target(bundle, parsed, target, query, audit=None, progress=None):
        calls.append(parsed.topK[target])
        return [SimpleNamespace(chunk_id=chunk_id, text=text, rank=rank, retrieval_methods=(), graph_pairs=(),
                                graph_pair_details=()) for rank, (chunk_id, text) in
                enumerate(results_by_k[parsed.topK[target]], 1)]

    service._search_target = search_target
    service._evidence = lambda hit, target, bundle: evidence(hit.chunk_id, hit.text)
    service._bundle = lambda version: SimpleNamespace(version="v", chunks={}, ownership_chunks=None)
    service._describer = lambda bundle: None
    result = service.search_evidence({
        "schemaVersion": "1.0", "runId": "r", "requestId": "q", "stage": "AI_SCREENING", "asOfDate": "2026-12-23", "datePolicy": "IN_FORCE",
        "claim": {"sentenceId": "s1", "text": "문구", "context": "", "startOffset": 0, "endOffset": 2},
        "product": {"title": "제품", "productCategory": "GENERAL_FOOD", "mainIngredients": [], "identifiers": {}}, "searchTargets": ["LEGAL_PROVISION"],
        "topK": {"LEGAL_PROVISION": top_k}})
    return [item.chunkId.split(":")[1] for item in result.results], calls


def test_appended_provisions_survive_top_k():
    ranked = [(f"d:{name}", name) for name in ("a", "b", "R012")]
    assert search({2: ranked}, 2) == (["a", "b", "R012"], [2])


def test_duplicate_backfill_keeps_appended_and_stops_at_top_k():
    first = [(f"{EDITION_A}:x", "같은 본문"), (f"{EDITION_B}:x", "같은 본문"), ("d:R012", "3호")]
    wide = [*first[:2], ("d:b", "b"), ("d:c", "c"), ("d:e", "e")]
    ids, calls = search({4: [*first, ("d:b", "b")], 8: wide}, 4)
    assert calls == [4, 8]
    assert ids == ["x", "R012", "b", "c"]


def test_backfill_not_needed_when_appended_rows_fill_top_k():
    first = [(f"{EDITION_A}:x", "같은 본문"), (f"{EDITION_B}:x", "같은 본문"), ("d:R012", "3호")]
    assert search({2: first}, 2) == (["x", "R012"], [2])
