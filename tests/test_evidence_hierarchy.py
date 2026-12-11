from types import SimpleNamespace

import pytest


def chunks():
    rows = []
    parent = None
    for level, ident, numbers in [("article", "a", (8,None,None,None)),
        ("paragraph", "p", (8,1,None,None)), ("item", "i", (8,1,3,None)),
        ("subitem", "m", (8,1,3,1))]:
        rows.append(dict(chunk_id=ident, document_id="doc", parent_id=parent, chunk_type=level,
            article=numbers[0], paragraph=numbers[1], item=numbers[2], subitem=numbers[3],
            source_path="law.json", source_page=2, source_span=level, text="원문"))
        parent = ident
    return {r["chunk_id"]:r for r in rows}


def test_hierarchy_uses_parent_metadata_and_keeps_ownership_separate(tmp_path):
    from src.retrieval.evidence_hierarchy import build_hierarchy
    (tmp_path / "law.json").write_text("원문", encoding="utf-8")
    h = build_hierarchy("m", chunks(), {"doc":{"title":"법령", "version":"v1"}}, tmp_path)
    assert h.complete
    assert [n.nodeType for n in h.nodes] == ["DOCUMENT","ARTICLE","PARAGRAPH","ITEM","SUBITEM"]
    assert [n.id for n in h.nodes] == ["doc","a","p","i","m"]
    assert h.nodes[-1].parentId == "i" and h.nodes[-1].subitem == 1
    assert [(e.fromId,e.toId,e.type,e.direction) for e in h.edges] == [
        ("a","doc","BELONGS_TO_DOCUMENT","OUTGOING"),("p","a","PARENT","OUTGOING"),
        ("i","p","PARENT","OUTGOING"),("m","i","PARENT","OUTGOING")]
    assert all(e.basis == "CHUNK_METADATA" for e in h.edges)
    assert h.nodes[-1].sourceSpan == "subitem"


@pytest.mark.parametrize("problem", ["missing", "cycle", "cross_document", "wrong_source", "invalid_parent"])
def test_bad_parent_never_becomes_a_verified_hierarchy(tmp_path, problem):
    from src.retrieval.evidence_hierarchy import build_hierarchy
    (tmp_path / "law.json").write_text("원문", encoding="utf-8")
    rows = chunks()
    if problem == "missing": rows.pop("i")
    if problem == "cycle": rows["i"]["parent_id"] = "m"
    if problem == "cross_document": rows["i"]["document_id"] = "other"
    if problem == "wrong_source": rows["i"]["source_path"] = "missing.json"
    if problem == "invalid_parent": rows["m"]["parent_id"] = ["i"]
    h = build_hierarchy("m", rows, {"doc":{"title":"법령"}}, tmp_path)
    assert not h.complete and h.issues
    assert h.nodes[-1].id == "m"
    assert all(n.documentId == "doc" for n in h.nodes)


def test_pair_edges_express_actual_storage_direction():
    from src.retrieval.evidence_paths import EvidencePath, PathStep, pair_path
    start = EvidencePath(originChunkId="a",targetChunkId="a",steps=[
        PathStep(kind="SEARCH",id="bm25",label="BM25"),PathStep(kind="CHUNK",id="a",label="별표")])
    path = pair_path(SimpleNamespace(chunkId="a",evidencePaths=[start]),
                     SimpleNamespace(chunkId="b",documentTitle="법률",citation="제8조"),"3")
    edges = [s for s in path.steps if s.kind == "RELATION"]
    assert [(s.fromId,s.toId,s.direction) for s in edges] == [("3","a","INCOMING"),("3","b","OUTGOING")]


def test_service_preserves_hierarchy_without_adding_search_candidates(adapter):
    from test_evidence_contract import request
    service, out, _, _ = adapter
    result = service.search_evidence(request(out.name,["LEGAL_PROVISION"]))
    assert [e.chunkId for e in result.results] == ["z:1"]
    assert result.results[0].hierarchy.targetChunkId == "z:1"
    assert result.results[0].hierarchy.documentId == "z"


@pytest.mark.parametrize("key,value", [("paragraph",[]), ("source_page","unknown"), ("source_span",{})])
def test_invalid_optional_ancestor_metadata_is_incomplete_not_search_failure(tmp_path,key,value):
    from src.retrieval.evidence_hierarchy import build_hierarchy
    (tmp_path / "law.json").write_text("원문",encoding="utf-8")
    rows = chunks()
    rows["p"][key] = value
    hierarchy = build_hierarchy("m",rows,{"doc":{"title":"법령"}},tmp_path)
    assert not hierarchy.complete and hierarchy.issues
    assert hierarchy.nodes[-1].id == "m"
    assert hierarchy.nodes[-1].subitem == 1


from test_evidence_contract import adapter  # noqa: E402,F401 - shared fixture
