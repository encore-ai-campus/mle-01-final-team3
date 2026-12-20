from types import SimpleNamespace

import pytest

from test_evidence_contract import adapter, request


def test_installed_118_index_metadata_alias_is_initialized():
    from src.retrieval.neo4j_cypher_retriever import ensure_filter_metadata
    official = SimpleNamespace(_node_embedding_property=None, _embedding_node_property="embedding")
    ensure_filter_metadata(official)
    assert official._node_embedding_property == "embedding"


def test_reference_route_is_preserved(adapter):
    from src.retrieval.graph_expansion import GraphLink
    from src.retrieval.evidence_contract import SearchRequest
    service, out, _, _ = adapter
    bundle = service._bundle(out.name)
    service.retriever_name = "neo4j_fused"
    service.graph = SimpleNamespace(referenced_provisions=lambda ids: [GraphLink(ids[0], "next:1", "제2조")])
    parsed = SearchRequest.model_validate(request(out.name, ["LEGAL_PROVISION"]))
    parsed.datePolicy = "FUTURE_PRECHECK"
    selected = bundle.retriever.search("광고", k=1, scope="law", as_of_date=parsed.asOfDate, date_policy="IN_FORCE")
    results = service._attach_reference(bundle, parsed, "광고", dict(k=5, scope="law", as_of_date=parsed.asOfDate,
        date_policy="FUTURE_PRECHECK"), selected)
    evidence = service._evidence(results[-1], "LEGAL_PROVISION", bundle)
    assert evidence.evidencePaths[0].originChunkId == "z:1"
    assert [s.id for s in evidence.evidencePaths[0].steps if s.kind == "RELATION"] == ["REFERENCES"]
    edge = next(s for s in evidence.evidencePaths[0].steps if s.kind == "RELATION")
    assert (edge.fromId, edge.toId, edge.direction) == ("z:1", "next:1", "OUTGOING")


def test_official_adapter_prefilters_before_top_k_and_preserves_fusion_paths(adapter):
    from src.retrieval.neo4j_cypher_retriever import Neo4jCypherDense
    from src.retrieval.fusion import FusedRetriever
    service, out, _, _ = adapter
    dense = service._bundle(out.name).dense
    calls = []

    class Official:
        def get_search_results(self, **kw):
            calls.append(kw)
            return SimpleNamespace(records=[{"chunk_id": "z:1", "score": 0.9,
                "pairs": [{"chunk_id": "next:1", "code": "3", "name":"기능성 오인", "rule_version":"v1"}]}])

    new = Neo4jCypherDense(dense, Official())
    hit = new.search("광고", k=1, scope="law", as_of_date="2026-12-01", date_policy="IN_FORCE")[0]
    assert calls[0]["filters"]["chunk_id"]["$in"] == ["z:1"]
    assert hit.graph_pairs == (("next:1", "3"),)
    fused = FusedRetriever.from_dense(new).search("광고", 1, "law", as_of_date="2026-12-01", date_policy="IN_FORCE")
    assert fused[0].graph_pairs == hit.graph_pairs
    assert fused[0].graph_pair_details == (("next:1","3","기능성 오인","v1"),)
    assert "neo4j-vector-cypher" in fused[0].retrieval_methods


def test_adapter_rejects_out_of_snapshot_results(adapter):
    from src.retrieval.neo4j_cypher_retriever import Neo4jCypherDense
    service, out, _, _ = adapter
    official = SimpleNamespace(get_search_results=lambda **kw: SimpleNamespace(records=[
        {"chunk_id": "unknown", "score": 1, "pairs": []}]))
    with pytest.raises(ValueError, match="candidate"):
        Neo4jCypherDense(service._bundle(out.name).dense, official).search("광고")


def test_new_mode_runs_through_existing_source_verification(adapter, monkeypatch):
    import src.retrieval.neo4j_cypher_retriever as NC
    from src.retrieval.search_evidence import EvidenceSearchService
    service, out, f, _ = adapter
    original = service._bundle(out.name).dense
    def create(dense):
        class Official:
            def get_search_results(self, **kw):
                wanted = kw["filters"]["chunk_id"]["$in"]
                return SimpleNamespace(records=[{"chunk_id": cid, "score": 1, "pairs": []} for cid in wanted])
        return NC.Neo4jCypherDense(dense, Official())
    monkeypatch.setattr(NC, "from_env", create)
    new = EvidenceSearchService(index_root=f["out_root"], chunk_path=f["chunk_path"],
                                source_root=f["chunk_path"].parent, retriever="neo4j_fused")
    response = new.search_evidence(request(out.name))
    assert response.status == "FOUND"
    assert response.results[0].evidencePaths[0].targetChunkId == "z:1"
    (f["chunk_path"].parent / original.chunks[0]["source_path"]).unlink()
    response = new.search_evidence(request(out.name))
    assert response.targetStatuses["LEGAL_PROVISION"].status == "FAILED"
    assert response.failure.failures[0].code == "SOURCE_VERIFICATION_FAILED"


def test_graph_path_only_attached_after_date_and_source_checks(adapter):
    from dataclasses import replace
    service, out, _, _ = adapter
    bundle = service._bundle(out.name)
    service.retriever_name = "neo4j_fused"
    from test_graph_expansion import FakeGraph
    service.graph = FakeGraph(targets=())
    old_search = bundle.retriever.search
    bundle.retriever.search = lambda *args, **kw: [replace(h, graph_pairs=(("next:1", "3"),),
        retrieval_methods=("neo4j-vector-cypher",)) for h in old_search(*args, **kw)]
    req = request(out.name, ["LEGAL_PROVISION"])
    assert [x.chunkId for x in service.search_evidence(req).results] == ["z:1"]
    req["datePolicy"] = "FUTURE_PRECHECK"
    req["topK"] = {"LEGAL_PROVISION": 1}
    result = service.search_evidence(req)
    assert {x.chunkId for x in result.results} == {"z:1", "next:1"}
    path = result.results[-1].evidencePaths[0]
    assert path.originChunkId == "z:1" and path.targetChunkId == "next:1"
    assert [s.id for s in path.steps if s.kind == "RELATION"] == ["DEFINED_BY", "DEFINED_BY"]


def test_graph_disabled_does_not_consume_embedded_links(adapter):
    from dataclasses import replace
    service, out, _, _ = adapter
    bundle = service._bundle(out.name)
    service.retriever_name = "neo4j_fused"
    original = bundle.retriever.search
    bundle.retriever.search = lambda *a, **kw: [replace(h, graph_pairs=(("next:1", "3"),),
        retrieval_methods=("neo4j-vector-cypher",)) for h in original(*a, **kw)]
    req = request(out.name, ["LEGAL_PROVISION"])
    req["datePolicy"], req["topK"] = "FUTURE_PRECHECK", {"LEGAL_PROVISION":1}
    assert len(service.search_evidence(req).results) == 1


# ── Neo4j 장애 대체 (SEARCH_NEO4J_FALLBACK, 2026-12-20) ─────────────────

class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FlakyOfficial:
    """처음 fail번은 장애, 그다음은 받은 후보를 그대로 돌려주는 공식 검색기 대역."""

    def __init__(self, fail=1):
        self.fail, self.calls = fail, 0

    def get_search_results(self, **kw):
        self.calls += 1
        if self.calls <= self.fail:
            raise ConnectionError("Neo4j 연결 끊김")
        return SimpleNamespace(records=[{"chunk_id": cid, "score": 1.0, "pairs": []}
                                        for cid in kw["filters"]["chunk_id"]["$in"]])


def test_search_failure_falls_back_to_dense_then_pauses_and_recovers(adapter):
    from src.retrieval.neo4j_cypher_retriever import FALLBACK_METHOD, Neo4jCypherDense
    service, out, _, _ = adapter
    dense, clock, official = service._bundle(out.name).dense, Clock(), FlakyOfficial(fail=1)
    new = Neo4jCypherDense(dense, official, fallback=True, cooldown=60, clock=clock)
    kw = dict(k=1, scope="law", as_of_date="2026-12-01", date_policy="IN_FORCE")
    first = new.search("광고", **kw)
    assert [h.chunk_id for h in first] == [h.chunk_id for h in dense.search("광고", **kw)]  # 기존 dense와 같은 결과
    assert FALLBACK_METHOD in first[0].retrieval_methods and new.fallback_count == 1      # 대체 표시를 남긴다
    new.search("광고", **kw)
    assert official.calls == 1                       # 쉬는 동안은 Neo4j를 부르지 않는다
    clock.now += 61
    again = new.search("광고", **kw)
    assert official.calls == 2 and "neo4j-vector-cypher" in again[0].retrieval_methods  # 다시 Neo4j로


def test_without_fallback_neo4j_failure_still_raises(adapter):
    from src.retrieval.neo4j_cypher_retriever import Neo4jCypherDense
    service, out, _, _ = adapter
    with pytest.raises(ConnectionError):
        Neo4jCypherDense(service._bundle(out.name).dense, FlakyOfficial(fail=1)).search("광고")


def test_from_env_starts_on_dense_when_snapshot_missing_and_reconnects_later(adapter, monkeypatch):
    import src.retrieval.neo4j_cypher_retriever as NC
    service, out, _, _ = adapter
    dense, clock, state = service._bundle(out.name).dense, Clock(), {"ready": False}

    def connect(d):
        if not state["ready"]:
            raise ValueError("Neo4j retrieval snapshot missing or mismatched")
        return FlakyOfficial(fail=0), None

    monkeypatch.setattr(NC, "_connect", connect)
    monkeypatch.setattr(NC.time, "monotonic", clock)
    new = NC.from_env(dense, fallback=True)          # 시작 점검 실패여도 검색기는 만들어진다
    assert new.official is None
    hits = new.search("광고", k=1, scope="law", as_of_date="2026-12-01", date_policy="IN_FORCE")
    assert hits and NC.FALLBACK_METHOD in hits[0].retrieval_methods
    state["ready"] = True                            # 운영자가 벡터를 적재했다
    clock.now += NC.FALLBACK_COOLDOWN_SECONDS + 1
    hits = new.search("광고", k=1, scope="law", as_of_date="2026-12-01", date_policy="IN_FORCE")
    assert new.official is not None and "neo4j-vector-cypher" in hits[0].retrieval_methods


def test_from_env_without_fallback_raises_on_missing_snapshot(adapter, monkeypatch):
    import src.retrieval.neo4j_cypher_retriever as NC
    service, out, _, _ = adapter

    def connect(d):
        raise ValueError("Neo4j retrieval snapshot missing or mismatched")

    monkeypatch.setattr(NC, "_connect", connect)
    with pytest.raises(ValueError, match="snapshot"):
        NC.from_env(service._bundle(out.name).dense, fallback=False)
    assert NC.fallback_enabled({}) and not NC.fallback_enabled({"SEARCH_NEO4J_FALLBACK": "off"})


def test_service_search_stays_found_when_neo4j_is_down(adapter, monkeypatch):
    import src.retrieval.neo4j_cypher_retriever as NC
    from src.retrieval.search_evidence import EvidenceSearchService
    service, out, f, _ = adapter

    def down(d):
        raise ConnectionError("Neo4j 꺼짐")

    monkeypatch.setattr(NC, "_connect", down)
    monkeypatch.setenv("SEARCH_NEO4J_FALLBACK", "on")
    fused = EvidenceSearchService(index_root=f["out_root"], chunk_path=f["chunk_path"],
                                  source_root=f["chunk_path"].parent, retriever="fused")
    new = EvidenceSearchService(index_root=f["out_root"], chunk_path=f["chunk_path"],
                                source_root=f["chunk_path"].parent, retriever="neo4j_fused")
    expected, actual = fused.search_evidence(request(out.name)), new.search_evidence(request(out.name))
    assert actual.status == "FOUND"                  # 심의가 멈추지 않는다
    assert [r.chunkId for r in actual.results] == [r.chunkId for r in expected.results]  # 기존 검색과 같은 근거
