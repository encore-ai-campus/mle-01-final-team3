"""Completion -> persisted finding JSON -> review detail, with old report compatibility."""
from tests.helpers import LAW, complete, detail, finding, new_review, report


def hierarchy():
    return {"documentId":"doc", "targetChunkId":"law:8", "complete":True,"issues":[], "nodes":[
        {"id":"doc","nodeType":"DOCUMENT","label":"법률","documentId":"doc","parentId":None},
        {"id":"law:8","nodeType":"ITEM","label":"제8조 제1항 제3호","documentId":"doc","parentId":"doc",
         "article":8,"paragraph":1,"item":3}],
        "edges":[{"type":"BELONGS_TO_DOCUMENT","fromId":"law:8","toId":"doc","direction":"OUTGOING","basis":"CHUNK_METADATA"}]}


def test_observed_paths_survive_completion_and_detail(mkt, agent_http):
    review_id, run_id = new_review(mkt)
    path = {"originChunkId": "annex:1", "targetChunkId": "law:8", "steps": [
        {"kind":"SEARCH", "id":"neo4j-vector-cypher", "label":"Neo4j 벡터 검색"},
        {"kind":"CHUNK", "id":"annex:1", "label":"별표 1"},
        {"kind":"RELATION", "id":"DEFINED_BY", "label":"← 정의 조항", "fromId":"3","toId":"annex:1","direction":"INCOMING"},
        {"kind":"VIOLATION_TYPE", "id":"3", "label":"위반 유형 3"},
        {"kind":"RELATION", "id":"DEFINED_BY", "label":"정의 조항 →", "fromId":"3","toId":"law:8","direction":"OUTGOING"},
        {"kind":"CHUNK", "id":"law:8", "label":"법 제8조"}]}
    body = report(findings=[finding(sources=[{**LAW,"chunkId":"law:8","documentId":"doc","hierarchy":hierarchy()}], evidencePaths=[path])])
    response = complete(agent_http, run_id, review_id, report=body)
    assert response.status_code == 200, response.text
    saved = detail(mkt, review_id)["report"]["findings"][0]
    assert [{k:v for k,v in step.items() if v is not None} for step in saved["evidencePaths"][0]["steps"]] == path["steps"]
    assert saved["sources"][0]["hierarchy"]["nodes"][-1]["item"] == 3
    assert saved["sources"][0]["hierarchy"]["edges"] == hierarchy()["edges"]
    assert complete(agent_http, run_id, review_id, report=body).status_code == 200


def test_completion_rejects_unrelated_path(mkt, agent_http):
    review_id, run_id = new_review(mkt)
    path = {"originChunkId":"x", "targetChunkId":"not-cited", "steps":[
        {"kind":"SEARCH", "id":"bm25", "label":"BM25"},
        {"kind":"CHUNK", "id":"x", "label":"원문"}]}
    response = complete(agent_http, run_id, review_id, report=report(findings=[finding(evidencePaths=[path])]))
    assert response.status_code == 422


def test_completion_rejects_cross_document_hierarchy(mkt, agent_http):
    review_id, run_id = new_review(mkt)
    response = complete(agent_http,run_id,review_id,report=report(findings=[finding(sources=[
        {**LAW,"chunkId":"law:8","documentId":"other","hierarchy":hierarchy()}])]))
    assert response.status_code == 422


def test_completion_rejects_fake_complete_hierarchy(mkt, agent_http):
    review_id, run_id = new_review(mkt)
    data = hierarchy()
    data["edges"] = []
    response = complete(agent_http,run_id,review_id,report=report(findings=[finding(sources=[
        {**LAW,"chunkId":"law:8","documentId":"doc","hierarchy":data}])]))
    assert response.status_code == 422
