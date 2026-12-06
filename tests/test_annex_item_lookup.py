"""구조 조회 보완: 별표 1 호 머리행에 딸린 목 행만, 같은 날짜·범위 정책과 원문 검증으로 붙인다."""
import json

import pytest

from conftest import FakeEmbedder
from src.retrieval.dense_index import DenseRetriever, build_dense_index
from src.retrieval.search_snapshot import annex_item_search, merge_supplementary

HEAD, ITEM_A, ITEM_B, OTHER_HO, OTHER_DOC = "z:B001:R1", "z:B001:R2", "z:B001:R3", "z:B001:R9", "y:B001:R2"
CODES = {HEAD: ["5-가", "5-나"], ITEM_A: ["5-가"], ITEM_B: ["5-나"], OTHER_HO: ["1-가"], OTHER_DOC: ["5-가"]}


@pytest.fixture
def annex_adapter(retrieval_corpus, monkeypatch):
    from src.retrieval.search_evidence import EvidenceSearchService
    f = retrieval_corpus
    rows = [json.loads(line) for line in f["chunk_path"].read_text(encoding="utf-8").splitlines()]
    for cid, text in ((HEAD, "5. 소비자를 기만하는 다음 각 목의 표시"), (ITEM_A, "가. 기만 가목"),
                      (ITEM_B, "나. 기만 나목"), (OTHER_HO, "가. 질병 예방")):
        rows.append({"document_id": "z", "chunk_id": cid, "chunk_type": "item", "text": text,
                     "source_path": "data/data_parsing/law/z.json", "source_span": "별표 1", "source_page": 1})
    f["chunk_path"].write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    for chunk in rows:
        path = f["chunk_path"].parent / chunk["source_path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
    out = build_dense_index(embedder=FakeEmbedder(), **{k: v for k, v in f.items() if k != "chunks"})
    original_load = DenseRetriever.load.__func__
    monkeypatch.setattr(DenseRetriever, "load", classmethod(
        lambda cls, path, **kw: original_load(cls, path, **(kw | {"embedder": kw.get("embedder") or FakeEmbedder()}))))
    service = EvidenceSearchService(index_root=f["out_root"], chunk_path=f["chunk_path"],
                                    source_root=f["chunk_path"].parent, retriever="dense")
    service._annex1_codes = dict(CODES)
    return service, out


def req(version, targets=("LEGAL_PROVISION",), request_id="req-1:retry1"):
    return {"schemaVersion": "1.0", "requestId": request_id, "runId": "run-1", "stage": "AI_SCREENING",
            "claim": {"sentenceId": "s1", "text": "광고", "context": "", "startOffset": 0, "endOffset": 2},
            "product": {"title": "제품", "productCategory": "GENERAL_FOOD", "mainIngredients": [], "identifiers": None},
            "searchTargets": list(targets), "asOfDate": "2026-12-01", "datePolicy": "IN_FORCE",
            "topK": {t: 10 for t in targets}, "indexVersion": version}


def test_items_of_head_only_same_document_and_ho_with_origin(annex_adapter):
    service, out = annex_adapter
    result = service.annex_items(req(out.name), [HEAD])
    assert result.status == "FOUND" and result.indexVersion == out.name
    assert [r.chunkId for r in result.results] == [ITEM_A, ITEM_B]  # 다른 호·다른 문서·머리행 자신은 제외
    assert all(r.supportingSources[0].chunkId == HEAD for r in result.results)
    assert result.results[0].quote == "가. 기만 가목" and result.targetStatuses["LEGAL_PROVISION"].count == 2


def test_non_head_or_unknown_chunk_returns_no_match(annex_adapter):
    service, out = annex_adapter
    assert service.annex_items(req(out.name), [ITEM_A]).status == "NO_MATCH"  # 목 행은 머리행이 아님
    assert service.annex_items(req(out.name), ["z:none"]).status == "NO_MATCH"


def test_rejects_other_targets(annex_adapter):
    service, out = annex_adapter
    result = service.annex_items(req(out.name, ("LEGAL_PROVISION", "REFERENCE_CASE")), [HEAD])
    assert result.status == "FAILED" and result.failure.code == "INVALID_REQUEST"


def _evidence(cid):
    return {"evidenceId": None, "evidenceType": "LEGAL_PROVISION", "documentId": cid.split(":")[0], "chunkId": cid,
            "documentTitle": "법", "documentVersion": None, "citation": "별표 1", "quote": cid,
            "quoteStartOffset": 0, "quoteEndOffset": len(cid),
            "source": {"url": None, "path": "x", "page": None, "span": None}, "effectiveFrom": None,
            "effectiveTo": None, "temporalStatus": "UNKNOWN", "applicability": "UNVERIFIED", "conditions": [],
            "score": {"retrieval": 0.1, "rerank": None}}


def _initial():
    request = req("idx", ("LEGAL_PROVISION", "REFERENCE_CASE"), request_id="req-1")
    response = {"schemaVersion": "1.0", "requestId": "req-1", "sentenceId": "s1", "status": "FOUND",
                "asOfDate": "2026-12-01", "datePolicy": "IN_FORCE", "indexVersion": "idx",
                "targetStatuses": {"LEGAL_PROVISION": {"status": "FOUND", "count": 1, "failure": None},
                                   "REFERENCE_CASE": {"status": "NO_MATCH", "count": 0, "failure": None}},
                "results": [_evidence(HEAD)], "failure": None}
    return request, response


def test_annex_item_search_keeps_initial_order_and_pins_index():
    request, response = _initial()
    calls = []

    def lookup(retry_request, heads):
        calls.append((retry_request, heads))
        return {**response, "requestId": retry_request["requestId"],
                "targetStatuses": {"LEGAL_PROVISION": {"status": "FOUND", "count": 2, "failure": None}},
                "results": [_evidence(HEAD), _evidence(ITEM_A)]}

    retry_request, retry, merged = annex_item_search(lookup, request, response, [HEAD, HEAD])
    assert calls[0][1] == [HEAD]  # 중복 제거
    assert retry_request["requestId"] == "req-1:retry1" and retry_request["indexVersion"] == "idx"
    assert retry_request["searchTargets"] == ["LEGAL_PROVISION"]
    assert [r["chunkId"] for r in merged["results"]] == [HEAD, ITEM_A]  # 최초 그대로 + 새 목 행만
    assert merged == merge_supplementary(response, retry)


def test_annex_item_search_rejects_heads_not_in_initial_results():
    request, response = _initial()
    with pytest.raises(ValueError):
        annex_item_search(lambda *_: None, request, response, [ITEM_A])
    with pytest.raises(ValueError):
        annex_item_search(lambda *_: None, request, response, [])
