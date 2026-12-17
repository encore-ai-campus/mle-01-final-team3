from src.retrieval.graph_expansion import REFERENCE_QUERY
from src.retrieval.hop_expansion import SIBLING_QUERY, expand_hops


def fake_graph(refs, siblings):
    calls = []

    def run(query, ids):
        calls.append((query, list(ids)))
        table = refs if query == REFERENCE_QUERY else siblings if query == SIBLING_QUERY else None
        assert table is not None
        return [r for r in table if r["origin"] in ids]
    return run, calls


def ticker():
    t = iter(range(0, 1000))
    return lambda: next(t) / 1000


def test_hop3_adds_references_capped_per_origin_and_skips_present():
    refs = [{"origin": "R021", "chunk_id": f"A002:I00{i}", "code": "제2조 각 호"} for i in range(1, 6)]
    refs.append({"origin": "R021", "chunk_id": "P1", "code": "x"})  # 이미 검색 결과에 있음
    run, _ = fake_graph(refs, [])
    result = expand_hops(["R021", "P1"], run, ref_cap=3, clock=ticker())
    assert [a.chunk_id for a in result.added[3]] == ["A002:I001", "A002:I002", "A002:I003"]
    assert {a.relation for a in result.added[3]} == {"REFERENCES"}
    assert result.added[2] == [] and result.added[5] == []
    assert result.ids_through(2) == []


def test_hop5_ranks_siblings_and_keeps_top_n():
    refs = [{"origin": "R021", "chunk_id": "I001", "code": ""}]
    siblings = [{"origin": "I001", "chunk_id": c, "code": "doc"} for c in ("S1", "S2", "S3", "R021")]
    run, calls = fake_graph(refs, siblings)
    result = expand_hops(["R021"], run, rank=lambda cands: ["S3", "S1", "S2"], sibling_cap=2, clock=ticker())
    assert [a.chunk_id for a in result.added[5]] == ["S3", "S1"]  # 이미 있는 R021은 후보에서 빠짐
    assert result.candidates[5] == 3
    assert result.ids_through(5) == ["I001", "S3", "S1"]
    assert calls[1] == (SIBLING_QUERY, ["I001"])  # 5홉은 인용 조항에서만 출발


def test_no_references_means_no_hop5_query():
    run, calls = fake_graph([], [{"origin": "R021", "chunk_id": "S1"}])
    result = expand_hops(["R021"], run, rank=lambda c: sorted(c), clock=ticker())
    assert result.ids_through(5) == []
    assert [q for q, _ in calls] == [REFERENCE_QUERY]


def test_elapsed_is_cumulative_by_hop():
    refs = [{"origin": "R021", "chunk_id": "I001", "code": ""}]
    run, _ = fake_graph(refs, [])
    result = expand_hops(["R021"], run, clock=ticker())
    assert result.ms_through(2) == 0.0
    assert result.ms_through(3) <= result.ms_through(5)


def test_empty_base_returns_empty():
    run, calls = fake_graph([], [])
    assert expand_hops([], run).ids_through(5) == []
    assert calls == []
