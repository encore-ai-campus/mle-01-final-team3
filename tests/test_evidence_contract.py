"""Final contract adapter tests on real tiny indexes, with a deterministic encoder."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import logging
import threading
import time

import pytest

from conftest import FakeEmbedder
from src.retrieval.dense_index import DenseRetriever, build_dense_index


def request(version=None, targets=None):
    targets = targets or ["LEGAL_PROVISION", "REFERENCE_CASE"]
    result = {
        "schemaVersion": "1.0", "requestId": "req-1", "runId": "run-1", "stage": "AI_SCREENING",
        "claim": {"sentenceId": "s1", "text": "광고 😀", "context": "앞뒤 문맥", "startOffset": 2, "endOffset": 6},
        "product": {"title": "제품", "productCategory": "GENERAL_FOOD", "mainIngredients": [], "identifiers": None},
        "searchTargets": targets, "asOfDate": "2026-12-01", "datePolicy": "IN_FORCE",
        "topK": {t: 2 for t in targets},
    }
    if version is not None:
        result["indexVersion"] = version
    return result


@pytest.fixture
def adapter(retrieval_corpus, monkeypatch):
    from src.retrieval.search_evidence import EvidenceSearchService
    f = retrieval_corpus
    for chunk in f["chunks"]:
        path = f["chunk_path"].parent / chunk["source_path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"text": chunk["text"]}, ensure_ascii=False), encoding="utf-8")
    out = build_dense_index(embedder=FakeEmbedder(), **{k:v for k,v in f.items() if k != "chunks"})
    original_load = DenseRetriever.load.__func__
    loads = []
    def load(cls, path, **kw):
        loads.append(kw.get("embedder"))
        return original_load(cls, path, **(kw | {"embedder": kw.get("embedder") or FakeEmbedder()}))
    monkeypatch.setattr(DenseRetriever, "load", classmethod(load))
    service = EvidenceSearchService(index_root=f["out_root"], chunk_path=f["chunk_path"],
                                    source_root=f["chunk_path"].parent, retriever="dense")
    return service, out, f, loads


def test_found_preserves_contract_quote_offsets_and_source(adapter, caplog):
    service, out, f, _ = adapter
    with caplog.at_level(logging.INFO, logger="src.retrieval.search_evidence"):
        result = service.search_evidence(request(out.name))
    assert result.status == "FOUND" and result.failure is None
    wire = result.model_dump(mode="json")
    assert wire["schemaVersion"] == "1.0" and wire["requestId"] == "req-1" and wire["sentenceId"] == "s1"
    assert wire["asOfDate"] == "2026-12-01" and wire["datePolicy"] == "IN_FORCE"
    assert [r["evidenceType"] for r in wire["results"]] == ["LEGAL_PROVISION", "REFERENCE_CASE"]
    law, case = wire["results"]
    assert law["chunkId"] == "z:1" and law["documentId"] == "z"
    assert law["documentVersion"] == "v1" and law["citation"] == "제8조"
    assert law["temporalStatus"] == "IN_FORCE"
    assert case["quote"] == "광고 사례 😀" and case["quoteEndOffset"] == 7
    assert case["citation"] is None and case["temporalStatus"] == "UNKNOWN"
    for row in wire["results"]:
        assert row["evidenceId"] is None and row["applicability"] == "UNVERIFIED"
        assert row["quoteStartOffset"] == 0 and row["quoteEndOffset"] == len(row["quote"])
        assert row["source"]["url"] is None and row["source"]["page"] == 1
        assert row["score"]["rerank"] is None and row["conditions"] == []
    assert sum(t["count"] for t in wire["targetStatuses"].values()) == len(wire["results"])
    assert any(getattr(r, "run_id", None) == "run-1" for r in caplog.records)


def test_fused_search_rejects_old_dense_text_format(adapter):
    from src.retrieval.dense_index import _version
    from src.retrieval.search_evidence import EvidenceSearchService, SearchFailure

    _, out, f, _ = adapter
    manifest_path = out / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ids = json.loads((out / "chunk_ids.json").read_text(encoding="utf-8"))
    old_version = _version(manifest["model"], manifest["corpus"]["sha256"], manifest["metadata"], ids,
                           False, "ctx-v1")
    old_dir = out.parent / old_version
    out.rename(old_dir)
    manifest["index_version"] = old_version
    manifest["index_text_format"] = "ctx-v1"
    (old_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    service = EvidenceSearchService(index_root=f["out_root"], chunk_path=f["chunk_path"],
                                    source_root=f["chunk_path"].parent, retriever="fused")
    with pytest.raises(SearchFailure, match="rebuild"):
        service.initialize(old_version)


def test_no_match_is_explicit_and_product_fact_without_number_is_empty(adapter):
    service, out, _, _ = adapter
    req = request(out.name)
    req["filters"] = {"chunkTypes": ["table"]}
    result = service.search_evidence(req)
    assert result.status == "NO_MATCH" and result.results == [] and result.failure is None
    req = request(out.name, ["LEGAL_PROVISION", "PRODUCT_FACT"])
    result = service.search_evidence(req)
    assert result.status == "FOUND" and len(result.results) == 1
    assert result.targetStatuses["PRODUCT_FACT"].status == "NO_MATCH"
    assert result.failure is None


@pytest.mark.parametrize("targets,want", [
    (["PRODUCT_FACT"], "NO_MATCH"),
    (["ALLOWED_PHRASE", "PRODUCT_FACT"], "PARTIAL"),
])
def test_product_fact_without_number_never_loads_model(adapter, targets, want):
    service, out, _, loads = adapter
    result = service.search_evidence(request(out.name, targets))
    assert result.status == want and result.indexVersion == "structured-recognition-v1"
    assert result.results == [] and loads == []


@pytest.mark.parametrize("change", [
    {"schemaVersion": "2.0"}, {"asOfDate": "2026-02-30"}, {"datePolicy": "other"},
    {"stage": "other"}, {"topK": {"LEGAL_PROVISION": True, "REFERENCE_CASE": 2}},
    {"topK": {"LEGAL_PROVISION": 0}}, {"searchTargets": ["LEGAL_PROVISION", "LEGAL_PROVISION"]},
    {"searchTargets": []}, {"filters": {"chunkTypes": [{}]}},
])
def test_invalid_request_does_not_load_index(adapter, change):
    service, out, _, loads = adapter
    req = request(out.name) | change
    result = service.search_evidence(req)
    assert result.status == "FAILED" and result.failure.code == "INVALID_REQUEST"
    assert result.requestId == "req-1" and result.results == [] and loads == []


def test_invalid_offsets_and_unknown_filter(adapter):
    service, out, _, loads = adapter
    req = request(out.name)
    req["claim"]["endOffset"] = 1
    assert service.search_evidence(req).failure.code == "INVALID_REQUEST"
    req = request(out.name)
    req["filters"] = {"productCategory": "GENERAL_FOOD"}
    result = service.search_evidence(req)
    assert result.failure.code == "UNSUPPORTED_FILTER" and loads == []
    assert result.targetStatuses["LEGAL_PROVISION"].count == 0


def test_missing_version_does_not_use_default(adapter):
    service, out, _, _ = adapter
    service.initialize(out.name)
    result = service.search_evidence(request("missing"))
    assert result.status == "FAILED" and result.indexVersion is None
    assert result.failure.code == "INDEX_NOT_FOUND"


def test_preload_reuses_index_for_sequential_and_concurrent_requests(adapter):
    service, out, _, loads = adapter
    service.initialize(out.name)
    service.initialize(out.name)
    req = request()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(service.search_evidence, [req] * 8))
    assert all(r.status == "FOUND" for r in results)
    assert len(loads) == 1


def test_new_index_with_same_model_reuses_encoder_and_default_stays_pinned(adapter):
    service, out, f, loads = adapter
    service.initialize(out.name)
    second = build_dense_index(embedder=FakeEmbedder(), limit=3, **{k:v for k,v in f.items() if k != "chunks"})
    result = service.search_evidence(request(second.name))
    assert result.indexVersion == second.name
    assert len(loads) == 2 and loads[0] is None and isinstance(loads[1], FakeEmbedder)
    assert service.search_evidence(request()).indexVersion == out.name


def test_target_failure_discards_only_failed_target(adapter, monkeypatch):
    service, out, _, _ = adapter
    service.initialize(out.name)
    original = DenseRetriever.search
    def search(self, query, **kw):
        if kw["scope"] == "law":
            raise TimeoutError("search timeout")
        return original(self, query, **kw)
    monkeypatch.setattr(DenseRetriever, "search", search)
    result = service.search_evidence(request())
    assert result.status == "PARTIAL"
    assert [r.evidenceType for r in result.results] == ["REFERENCE_CASE"]
    assert result.targetStatuses["LEGAL_PROVISION"].failure.code == "TIMEOUT"
    assert result.targetStatuses["LEGAL_PROVISION"].failure.retryable


def test_missing_source_fails_one_target(adapter):
    service, out, f, _ = adapter
    (f["chunk_path"].parent / f["chunks"][0]["source_path"]).unlink()
    result = service.search_evidence(request(out.name))
    assert result.status == "PARTIAL" and len(result.results) == 1
    assert result.targetStatuses["LEGAL_PROVISION"].failure.code == "SOURCE_VERIFICATION_FAILED"


def test_fused_composite_version_round_trips(adapter):
    from src.retrieval.search_evidence import EvidenceSearchService
    _, out, f, loads = adapter
    service = EvidenceSearchService(index_root=f["out_root"], chunk_path=f["chunk_path"],
                                    source_root=f["chunk_path"].parent, retriever="fused")
    result = service.search_evidence(request(out.name))
    assert result.status == "FOUND" and result.indexVersion.startswith("bm25-")
    again = service.search_evidence(request(result.indexVersion))
    assert again.model_dump() == result.model_dump()
    assert len(loads) == 1


def test_concurrent_lazy_first_requests_load_once(adapter, monkeypatch):
    service, out, _, loads = adapter
    load = DenseRetriever.load.__func__
    def delayed(cls, *args, **kw):
        time.sleep(0.02)
        return load(cls, *args, **kw)
    monkeypatch.setattr(DenseRetriever, "load", classmethod(delayed))
    barrier = threading.Barrier(4)
    def search(_):
        barrier.wait()
        return service.search_evidence(request(out.name))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(search, range(4)))
    assert all(r.status == "FOUND" for r in results)
    assert len(loads) == 1


def test_public_function_and_repeated_startup_share_runtime(adapter, monkeypatch):
    import src.retrieval.search_evidence as api
    from src.retrieval.evidence_contract import SearchRequest
    _, out, f, loads = adapter
    monkeypatch.setattr(api, "_active_service", None)
    monkeypatch.setattr(api, "_services", {})
    kw = {"index_root": f["out_root"], "chunk_path": f["chunk_path"],
          "source_root": f["chunk_path"].parent, "retriever": "dense"}
    first = api.initialize_search(out.name, **kw)
    assert api.initialize_search(out.name, **kw) is first
    result = api.search_evidence(SearchRequest.model_validate(request()))
    assert result.status == "FOUND" and len(loads) == 1
    assert first.active_index_version == result.indexVersion == out.name


def test_fused_active_version_uses_response_prefix_without_loading_again(adapter):
    service, out, _, loads = adapter
    service.retriever_name = "fused"
    assert service.active_index_version is None
    service.initialize(out.name)
    loaded = len(loads)
    result = service.search_evidence(request())
    assert service.active_index_version == result.indexVersion
    assert service.active_index_version.endswith("+" + out.name)
    assert len(loads) == loaded


def test_quote_mismatch_fails_entire_target(adapter, monkeypatch):
    from dataclasses import replace
    service, out, _, _ = adapter
    original = DenseRetriever.search
    def mismatched(self, query, **kw):
        hits = original(self, query, **kw)
        if kw["scope"] == "law":
            return [replace(h, text="not the original") for h in hits]
        return hits
    monkeypatch.setattr(DenseRetriever, "search", mismatched)
    result = service.search_evidence(request(out.name))
    assert result.status == "PARTIAL" and len(result.results) == 1
    assert result.targetStatuses["LEGAL_PROVISION"].failure.code == "SOURCE_VERIFICATION_FAILED"


def test_failed_initialization_is_not_cached(adapter, monkeypatch):
    service, out, _, loads = adapter
    original = DenseRetriever.load.__func__
    attempts = 0
    def flaky(cls, *args, **kw):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("temporary missing file")
        return original(cls, *args, **kw)
    monkeypatch.setattr(DenseRetriever, "load", classmethod(flaky))
    assert service.search_evidence(request(out.name)).failure.code == "INDEX_INVALID"
    assert service.search_evidence(request(out.name)).status == "FOUND"
    assert attempts == 2 and len(loads) == 1


def test_invalid_manifest_shapes_return_failed_instead_of_escaping(adapter):
    service, out, _, _ = adapter
    path = out / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["model"]["name"] = 42
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = service.search_evidence(request(out.name))
    assert result.status == "FAILED" and result.failure.code == "INDEX_INVALID"


def test_future_policy_and_target_order_and_topk(adapter):
    service, out, _, _ = adapter
    req = request(out.name, ["REFERENCE_CASE", "LEGAL_PROVISION"])
    req["datePolicy"] = "FUTURE_PRECHECK"
    req["topK"] = {"REFERENCE_CASE": 1, "LEGAL_PROVISION": 1}
    result = service.search_evidence(req)
    assert [r.evidenceType for r in result.results] == ["REFERENCE_CASE", "LEGAL_PROVISION"]
    assert all(t.count == 1 for t in result.targetStatuses.values())
    req["topK"]["LEGAL_PROVISION"] = 10
    result = service.search_evidence(req)
    assert {r.chunkId for r in result.results} == {"book:1", "z:1", "next:1"}


def test_unexpected_search_error_is_reported_per_target(adapter, monkeypatch):
    service, out, _, _ = adapter
    def broken(*args, **kw):
        raise RuntimeError("backend unavailable")
    monkeypatch.setattr(DenseRetriever, "search", broken)
    result = service.search_evidence(request(out.name))
    assert result.status == "FAILED"
    assert result.indexVersion == out.name
    assert all(t.failure.code == "SEARCH_ERROR" and t.failure.retryable for t in result.targetStatuses.values())


def test_default_selection_ignores_naive_timestamps_instead_of_crashing(adapter):
    service, out, f, _ = adapter
    invalid = f["out_root"] / "invalid-naive"
    invalid.mkdir()
    (invalid / "manifest.json").write_text(json.dumps({"build": {"finished_at": "2026-12-01T23:59:59"}}), encoding="utf-8")
    result = service.search_evidence(request())
    assert result.status == "FOUND" and result.indexVersion == out.name


def test_invalid_date_has_no_applied_date_in_error_response(adapter):
    service, out, _, loads = adapter
    req = request(out.name) | {"asOfDate": "2026-02-30"}
    result = service.search_evidence(req)
    assert result.status == "FAILED" and result.asOfDate is None and loads == []


def test_product_category_demotes_inapplicable_documents_without_dropping(adapter, monkeypatch):
    import src.retrieval.product_applicability as PA
    service, out, _, _ = adapter
    req = request(out.name, ["LEGAL_PROVISION"])
    req["datePolicy"] = "FUTURE_PRECHECK"
    baseline = [r.chunkId for r in service.search_evidence(req).results]
    assert len(baseline) == 2
    first = baseline[0].split(":")[0]
    # Mark the top-ranked law document as health-functional-food only.
    original = PA.document_product_scope
    monkeypatch.setattr(PA, "document_product_scope",
                        lambda path: PA.HEALTH_FUNCTIONAL_FOOD if path and path.endswith(f"/{first}.json") else original(path))
    general = service.search_evidence(req).results
    assert [r.chunkId for r in general] == baseline[::-1]
    assert general[-1].conditions == ["productCategory=HEALTH_FUNCTIONAL_FOOD"] and general[0].conditions == []
    assert all(r.applicability == "UNVERIFIED" for r in general)
    req["product"]["productCategory"] = "HEALTH_FUNCTIONAL_FOOD"
    assert [r.chunkId for r in service.search_evidence(req).results] == baseline


@pytest.mark.parametrize("retriever", ["dense", "fused"])
def test_ad_copy_expansion_does_not_search_outside_judgment_set(adapter, monkeypatch, caplog, retriever):
    service, out, _, _ = adapter
    service.retriever_name = retriever
    original_search = DenseRetriever.search
    calls = []
    text = "면역력 강화, 피로회복"
    req = request(out.name)
    req["claim"] = {"sentenceId": "s1", "text": text, "context": "원문 문맥", "startOffset": 0, "endOffset": len(text)}
    req["filters"] = {"chunkTypes": ["item", "guide"]}

    def search(self, query, k=10, **kw):
        calls.append((query, {"k": k, **kw}))
        if kw["scope"] == "law" and query == text + "\n원문 문맥":
            return []
        return original_search(self, query, k=k, **kw)

    monkeypatch.setattr(DenseRetriever, "search", search)
    with caplog.at_level(logging.INFO, logger="src.retrieval.search_evidence"):
        result = service.search_evidence(req)
    law = [row for row in result.results if row.evidenceType == "LEGAL_PROVISION"]
    assert law == []  # The fixture has no judgment rows; derived queries cannot add arbitrary law chunks.
    assert req["claim"]["text"] == text
    assert all("allowed_chunk_ids" in kw for q, kw in calls
               if q != text + "\n원문 문맥" and kw["scope"] == "law")
    for _, kw in calls:
        assert kw["as_of_date"] == req["asOfDate"]
        assert kw["date_policy"] == req["datePolicy"]
        assert kw["filters"] == req["filters"]
    assert sum(kw["scope"] == "reference" for _, kw in calls) == 1
    assert any(getattr(record, "derived_query_rules", None) for record in caplog.records)
    assert not any(text in repr(record.__dict__) for record in caplog.records)
    assert {r.chunkId for r in result.results} == {"book:1"}


def test_expansion_does_not_bypass_explicit_chunk_type_filter(adapter):
    service, out, _, _ = adapter
    req = request(out.name, ["LEGAL_PROVISION"])
    text = "면역력 강화, 피로회복"
    req["claim"].update(text=text, startOffset=0, endOffset=len(text))
    req["filters"] = {"chunkTypes": ["table"]}
    result = service.search_evidence(req)
    assert result.status == "NO_MATCH" and result.results == []


def test_ad_copy_expansion_cannot_invent_a_missing_clause(adapter, monkeypatch):
    service, out, _, _ = adapter
    calls = []

    def empty(self, query, **kw):
        calls.append(query)
        return []

    monkeypatch.setattr(DenseRetriever, "search", empty)
    req = request(out.name, ["LEGAL_PROVISION"])
    text = "면역력 강화, 피로회복"
    req["claim"].update(text=text, context="", startOffset=0, endOffset=len(text))
    result = service.search_evidence(req)
    assert calls == [text]  # No judgment rows in this fixture, so no restricted expansion search.
    assert result.status == "NO_MATCH" and result.results == []


def test_unrelated_ad_copy_does_not_trigger_supplemental_search(adapter, monkeypatch):
    service, out, _, _ = adapter
    calls = []

    def empty(self, query, **kw):
        calls.append(query)
        return []

    monkeypatch.setattr(DenseRetriever, "search", empty)
    req = request(out.name, ["LEGAL_PROVISION"])
    text = "달콤하고 부드러운 꿀입니다."
    req["claim"].update(text=text, context="", startOffset=0, endOffset=len(text))
    assert service.search_evidence(req).status == "NO_MATCH"
    assert calls == [text]


def test_legal_target_prefers_cited_clause_within_same_priority_tier(adapter, monkeypatch):
    service, out, _, _ = adapter
    service.initialize(out.name)
    bundle = service._bundle(out.name)
    bundle.chunks["z:1"]["source_span"] = "page 1, lines 1-2"
    original_search = DenseRetriever.search

    def search(self, query, **kw):
        hits = original_search(self, query, **kw)
        return sorted(hits, key=lambda h: h.chunk_id != "z:1")

    monkeypatch.setattr(DenseRetriever, "search", search)
    req = request(out.name, ["LEGAL_PROVISION"])
    req["datePolicy"] = "FUTURE_PRECHECK"
    req["topK"] = {"LEGAL_PROVISION": 1}
    result = service.search_evidence(req)
    assert result.results[0].chunkId == "next:1"
    assert result.results[0].citation == "제8조"


def test_verification_separates_exact_reference_annotation_from_allowed_law(adapter):
    from scripts.verify_ad_copy_retrieval import evidence_metrics
    from src.supervisor.review_jobs import ReviewJob
    service, out, _, _ = adapter
    response = service.search_evidence(request(out.name))
    job = ReviewJob.model_validate({"schemaVersion": "1.0", "runId": "verify", "reviewId": "verify",
        "stage": "AI_SCREENING", "title": "제품", "productCategory": "GENERAL_FOOD",
        "channel": "DETAIL_PAGE", "mainIngredients": [], "text": "광고 😀", "attachments": []})
    expected = {"answer": {"relevant_chunk_ids": ["book:1"], "allowed_answer_chunk_ids": ["z:1"]},
                "violation_type_code": "3"}
    metrics = evidence_metrics(response, job, expected)
    assert metrics["exact_annotation_hit"] and metrics["allowed_answer_hit"]
    assert not metrics["exact_legal_annotation_hit"]
    expected["answer"]["relevant_chunk_ids"] = ["missing:1"]
    metrics = evidence_metrics(response, job, expected)
    assert not metrics["exact_annotation_hit"] and metrics["allowed_answer_hit"]
