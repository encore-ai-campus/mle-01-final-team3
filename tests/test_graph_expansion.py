"""GraphRAG 짝 조항 확장: 벡터 결과 뒤에만 붙고, 같은 날짜·범위 정책을 지키며, 그래프 장애는 검색을 막지 않는다."""
import pytest

from src.retrieval.graph_expansion import GraphLink, Neo4jGraphExpander, graph_expander_from_env
from test_evidence_contract import adapter, request  # noqa: F401 - pytest fixture 재사용


class FakeGraph:
    name = "fake-graph"

    def __init__(self, targets=("z:1", "old:1", "next:1", "book:1", "missing:1"), error=None):
        self.targets, self.error, self.calls = targets, error, []

    def paired_provisions(self, chunk_ids):
        self.calls.append(list(chunk_ids))
        if self.error:
            raise self.error
        return [GraphLink(origin, target, "5-카") for origin in chunk_ids for target in self.targets]


def with_graph(adapter, graph):
    service, out, f, _ = adapter
    service.graph = graph
    return service, out


def law(result):
    return [r for r in result.results if r.evidenceType == "LEGAL_PROVISION"]


def test_graph_pairs_follow_vector_results_and_keep_date_policy(adapter):
    service, out = with_graph(adapter, FakeGraph())
    req = request(out.name, ["LEGAL_PROVISION"])
    req["datePolicy"], req["topK"] = "FUTURE_PRECHECK", {"LEGAL_PROVISION": 1}
    service.graph = None
    plain = law(service.search_evidence(req))
    service.graph = FakeGraph()
    result = service.search_evidence(req)
    rows = law(result)
    assert len(plain) == 1 and rows[0] == plain[0]  # 벡터 결과는 그대로 앞에 남는다
    origin = plain[0]
    # 시행 예정(next)은 FUTURE_PRECHECK에서만, 만료(old)·참고 범위(book)·색인에 없는 청크는 제외
    assert {r.chunkId for r in rows} == {"z:1", "next:1"}
    added = rows[1]
    assert added.supportingSources[0].chunkId == origin.chunkId
    assert added.supportingSources[0].source == origin.source
    assert added.score.retrieval == origin.score.retrieval and added.applicability == "UNVERIFIED"
    assert result.targetStatuses["LEGAL_PROVISION"].count == 2
    assert service.graph.calls == [[origin.chunkId]]


def test_graph_pairs_respect_in_force_policy(adapter):
    service, out = with_graph(adapter, FakeGraph())
    result = service.search_evidence(request(out.name, ["LEGAL_PROVISION"]))
    assert [r.chunkId for r in law(result)] == ["z:1"]


def test_graph_is_only_used_for_legal_provisions(adapter):
    graph = FakeGraph()
    service, out = with_graph(adapter, graph)
    result = service.search_evidence(request(out.name, ["REFERENCE_CASE"]))
    assert [r.chunkId for r in result.results] == ["book:1"] and graph.calls == []


def test_graph_error_returns_vector_results_unchanged(adapter):
    service, out = with_graph(adapter, FakeGraph(error=RuntimeError("graph down")))
    result = service.search_evidence(request(out.name))
    assert result.status == "FOUND" and result.failure is None
    assert [r.chunkId for r in result.results] == ["z:1", "book:1"]


def test_graph_pair_error_drops_only_that_pair(adapter, monkeypatch):
    import src.retrieval.search_evidence as SE
    service, out = with_graph(adapter, FakeGraph(targets=("z:1", "next:1")))
    req = request(out.name, ["LEGAL_PROVISION"])
    req["datePolicy"], req["topK"] = "FUTURE_PRECHECK", {"LEGAL_PROVISION": 1}
    original = SE.make_hit

    def flaky(chunk, *args, **kwargs):
        if chunk["chunk_id"] == "next:1":
            raise AttributeError("broken pair")
        return original(chunk, *args, **kwargs)

    monkeypatch.setattr(SE, "make_hit", flaky)
    result = service.search_evidence(req)
    assert result.targetStatuses["LEGAL_PROVISION"].status == "FOUND"
    assert "next:1" not in [r.chunkId for r in law(result)] and len(law(result)) >= 1


def test_graph_pairs_use_search_retriever_metadata_without_dense(adapter):
    # BM25 진단처럼 dense 가 없는 묶음에서도 짝 조항을 붙인다
    service, out = with_graph(adapter, FakeGraph())
    bundle = service._bundle(out.name)
    service._bundle = lambda _: type(bundle)(bundle.version, None, bundle.retriever, bundle.chunks,
                                             bundle.registry, bundle.encoder_lock)
    req = request(out.name, ["LEGAL_PROVISION"])
    req["datePolicy"], req["topK"] = "FUTURE_PRECHECK", {"LEGAL_PROVISION": 1}
    assert {r.chunkId for r in law(service.search_evidence(req))} == {"z:1", "next:1"}


class FakeRecord(dict):
    def data(self):
        return dict(self)


class FakeDriver:
    def __init__(self, records=None, error=None):
        self.records, self.error, self.calls = records or [], error, []

    def session(self, **kw):
        driver = self

        class Session:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def run(self, query, **params):
                driver.calls.append((query, kw | params))
                if driver.error:
                    raise driver.error
                return [FakeRecord(r) for r in driver.records]
        return Session()


def test_neo4j_expander_maps_records_and_reads_selected_database():
    driver = FakeDriver([{"origin": "a", "chunk_id": "b", "code": "5-카"}])
    graph = Neo4jGraphExpander("bolt://x", "u", "p", "kgeval", driver_factory=lambda: driver)
    assert graph.paired_provisions(["a", "a", ""]) == [GraphLink("a", "b", "5-카")]
    query, kw = driver.calls[0]
    assert kw["ids"] == ["a"] and kw["database"] == "kgeval" and kw["default_access_mode"] == "READ"
    assert "DEFINED_BY" in query.text and query.timeout == graph.timeout
    assert graph.paired_provisions([]) == [] and len(driver.calls) == 1


def test_neo4j_failure_pauses_graph_queries_for_cooldown():
    now = [0.0]
    driver = FakeDriver(error=OSError("refused"))
    made = []
    graph = Neo4jGraphExpander("bolt://x", "u", "p", driver_factory=lambda: made.append(1) or driver,
                               cooldown=60, clock=lambda: now[0])
    assert graph.paired_provisions(["a"]) == []
    now[0] = 59
    assert graph.paired_provisions(["a"]) == [] and len(driver.calls) == 1
    now[0] = 61
    driver.error, driver.records = None, [{"origin": "a", "chunk_id": "b", "code": "3"}]
    assert graph.paired_provisions(["a"]) == [GraphLink("a", "b", "3")] and len(made) == 1


@pytest.mark.parametrize("env,expected", [
    ({}, None),
    ({"NEO4J_LOCAL_URI": "bolt://l", "NEO4J_LOCAL_USER": "u", "NEO4J_LOCAL_PASSWORD": "p"}, ("bolt://l", "kgeval")),
    ({"SEARCH_GRAPH_NEO4J_URI": "bolt://s", "SEARCH_GRAPH_NEO4J_USER": "u", "SEARCH_GRAPH_NEO4J_PASSWORD": "p",
      "SEARCH_GRAPH_NEO4J_DATABASE": "prod", "NEO4J_LOCAL_URI": "bolt://l"}, ("bolt://s", "prod")),
    ({"SEARCH_GRAPH_EXPANSION": "off", "NEO4J_LOCAL_URI": "bolt://l", "NEO4J_LOCAL_USER": "u",
      "NEO4J_LOCAL_PASSWORD": "p"}, None),
])
def test_graph_expander_from_env(env, expected):
    graph = graph_expander_from_env(env)
    assert (graph if graph is None else (graph._uri, graph.database)) == expected


def test_initialize_search_attaches_graph_only_when_requested(adapter, monkeypatch):
    import src.retrieval.search_evidence as api
    _, out, f, _ = adapter
    monkeypatch.setattr(api, "_active_service", None)
    monkeypatch.setattr(api, "_services", {})
    graph = FakeGraph()
    monkeypatch.setattr(api, "graph_expander_from_env", lambda: graph)
    kw = {"index_root": f["out_root"], "chunk_path": f["chunk_path"],
          "source_root": f["chunk_path"].parent, "retriever": "dense"}
    assert api.initialize_search(out.name, **kw).graph is None
    assert api.initialize_search(out.name, graph_expansion=True, **kw).graph is graph


def test_neo4j_referenced_provisions_uses_references_query():
    driver = FakeDriver([{"origin": "x:B001:R020", "chunk_id": "x:A002:I001", "code": "제2조 각 호"}])
    graph = Neo4jGraphExpander("bolt://x", "u", "p", "core", driver_factory=lambda: driver)
    assert graph.referenced_provisions(["x:B001:R020"]) == [GraphLink("x:B001:R020", "x:A002:I001", "제2조 각 호")]
    query, kw = driver.calls[0]
    assert "REFERENCES" in query.text and "DEFINED_BY" not in query.text and kw["database"] == "core"
