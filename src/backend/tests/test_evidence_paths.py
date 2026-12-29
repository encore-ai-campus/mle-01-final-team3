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


def test_rejected_candidate_audit_survives_save_and_detail(mkt,agent_http):
    review_id, run_id = new_review(mkt)
    audit = {"rejectedCandidates":[{"chunkId":"excluded:1","target":"LEGAL_PROVISION","stage":"LEGAL_GUARD",
        "reasonCode":"PRODUCT_CONFLICT","source":"original","requestId":"req-1","rank":4,"score":0.02,
        "scoreType":"RRF","originChunkId":None,"returned":False}],"totalRejected":1,"truncated":False,
        "reasonCounts":{"PRODUCT_CONFLICT":1},"coverage":"RETRIEVED_AND_GRAPH_CANDIDATES"}
    result = complete(agent_http,run_id,review_id,report=report(findings=[finding(candidateAudit=audit)]))
    assert result.status_code == 200,result.text
    assert detail(mkt,review_id)["report"]["findings"][0]["candidateAudit"] == audit


def test_rejected_candidate_names_survive_save_and_detail(mkt,agent_http):
    """Agent가 붙인 탈락 후보의 문서 이름·위치(title·label)가 저장 뒤에도 남아야 화면에 '이름 기록 없음'이 안 뜬다."""
    review_id, run_id = new_review(mkt)
    named = {"chunkId":"fffc5d1bca919a24:PG033:S0033","target":"LEGAL_PROVISION","stage":"LEGAL_GUARD",
        "reasonCode":"PRODUCT_CONFLICT","source":"original","requestId":"req-1","rank":1,"score":0.05,
        "scoreType":"RRF","originChunkId":None,"returned":False,
        "title":"건강기능식품의 기준 및 규격","label":"33쪽"}
    unnamed = {**named,"chunkId":"excluded:2","rank":2,"title":"  ","label":None}
    audit = {"rejectedCandidates":[named,unnamed],"totalRejected":2,"truncated":False,
        "reasonCounts":{"PRODUCT_CONFLICT":2},"coverage":"RETRIEVED_AND_GRAPH_CANDIDATES"}
    result = complete(agent_http,run_id,review_id,report=report(findings=[finding(candidateAudit=audit)]))
    assert result.status_code == 200,result.text
    saved = detail(mkt,review_id)["report"]["findings"][0]["candidateAudit"]["rejectedCandidates"]
    assert saved[0]["title"] == "건강기능식품의 기준 및 규격" and saved[0]["label"] == "33쪽"
    # 빈 이름은 버리지만 탈락 기록 자체는 남긴다
    assert saved[1]["chunkId"] == "excluded:2" and "title" not in saved[1] and "label" not in saved[1]


def test_rejected_candidate_audit_invalid_counts_discarded(mkt,agent_http,caplog):
    review_id, run_id = new_review(mkt)
    audit = {"rejectedCandidates":[],"totalRejected":2,"truncated":False,"reasonCounts":{}}
    result = complete(agent_http,run_id,review_id,report=report(findings=[finding(candidateAudit=audit)]))
    assert result.status_code == 200,result.text
    assert detail(mkt,review_id)["report"]["findings"][0]["candidateAudit"] is None
    assert "candidate audit failed" in caplog.text


def test_audit_serialization_failure_does_not_break_finding(monkeypatch,caplog):
    from app.reviews.schemas import CandidateAudit, Finding
    data = Finding.model_validate(finding(candidateAudit={"rejectedCandidates":[],"totalRejected":0,"reasonCounts":{}}))
    def broken(*args,**kwargs):
        raise RuntimeError("injected serialization error")
    monkeypatch.setattr(CandidateAudit,"model_dump",broken)
    wire = data.model_dump(mode="json",by_alias=True)
    assert wire["candidateAudit"] is None and wire["sentenceId"] == data.sentence_id
    assert "candidate audit failed" in caplog.text
