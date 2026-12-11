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
