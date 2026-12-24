from datetime import date
from types import SimpleNamespace

from src.retrieval.candidate_audit import CandidateAuditCollector
from test_evidence_contract import adapter, request  # noqa: F401


def test_collector_is_bounded_and_preserves_real_rank_and_score():
    audit = CandidateAuditCollector("req",limit=1)
    hit = SimpleNamespace(rank=3,score=0.125,components={"dense":{"rank":3}})
    audit.record("a","LEGAL_PROVISION","FINAL_SELECTION","SELECTION_NOT_RETAINED",hit=hit)
    audit.record("b","LEGAL_PROVISION","GRAPH_EXPANSION","CHUNK_NOT_FOUND",source="graph")
    audit.record("a","LEGAL_PROVISION","FINAL_SELECTION","SELECTION_NOT_RETAINED",hit=hit)
    result = audit.finish({("LEGAL_PROVISION","a")})
    assert result.totalRejected == 2 and result.truncated and len(result.rejectedCandidates) == 1
    item = result.rejectedCandidates[0]
    assert (item.rank,item.score,item.scoreType,item.returned) == (3,0.125,"RRF",True)
    assert sum(result.reasonCounts.values()) == 2
    assert CandidateAuditCollector().finish(set()).totalRejected == 0


def test_structural_zero_is_not_a_real_score_and_missing_id_does_not_raise():
    audit = CandidateAuditCollector()
    audit.record("structural","LEGAL_PROVISION","FINAL_SELECTION","SELECTION_NOT_RETAINED",
                 hit=SimpleNamespace(rank=6,score=0.0,score_kind="NOT_SCORED"))
    audit.record("","LEGAL_PROVISION","GRAPH_EXPANSION","CHUNK_NOT_FOUND",source="graph")
    result = audit.finish(set())
    assert result.totalRejected == 1
    assert result.rejectedCandidates[0].rank is None and result.rejectedCandidates[0].score is None
    assert result.rejectedCandidates[0].scoreType == "NOT_SCORED"


def test_reference_graph_policy_rejections_are_observed_without_reordering(adapter):
    from src.retrieval.graph_expansion import GraphLink
    from src.retrieval.evidence_contract import SearchRequest
    service, out, _, _ = adapter
    parsed = SearchRequest.model_validate(request(out.name,["LEGAL_PROVISION"]))
    bundle = service._bundle(out.name)
    selected = bundle.retriever.search("광고",k=1,scope="law",as_of_date=parsed.asOfDate,date_policy="IN_FORCE")
    service.graph = SimpleNamespace(referenced_provisions=lambda ids:[GraphLink("z:1","next:1","ref"),GraphLink("z:1","missing","ref")])
    options = dict(k=5,scope="law",as_of_date=parsed.asOfDate,date_policy=parsed.datePolicy)
    baseline = service._attach_reference(bundle,parsed,"광고",options,selected)
    audit = CandidateAuditCollector()
    actual = service._attach_reference(bundle,parsed,"광고",options,selected,audit=audit)
    assert actual == baseline
    reasons = {(e.chunkId,e.reasonCode) for e in audit.finish(set()).rejectedCandidates}
    assert ("next:1","DATE_POLICY_EXCLUDED") in reasons
    assert ("missing","CHUNK_NOT_FOUND") in reasons


def test_graph_rejections_have_reason_codes_without_changing_results(adapter):
    from test_graph_expansion import FakeGraph
    from src.retrieval.evidence_contract import SearchRequest
    service, out, _, _ = adapter
    req = request(out.name,["LEGAL_PROVISION"])
    parsed = SearchRequest.model_validate(req)
    bundle = service._bundle(out.name)
    plain = service._search_target(bundle,parsed,"LEGAL_PROVISION","광고")
    collector = CandidateAuditCollector(parsed.requestId)
    observed = service._search_target(bundle,parsed,"LEGAL_PROVISION","광고",audit=collector)
    assert plain == observed
    service.graph = FakeGraph()
    response = service.search_evidence(req)
    assert [r.chunkId for r in response.results] == ["z:1"]
    reasons = {(r.chunkId,r.reasonCode) for r in response.candidateAudit.rejectedCandidates}
    assert ("z:1","DUPLICATE") in reasons
    assert ("next:1","DATE_POLICY_EXCLUDED") in reasons
    assert ("old:1","DATE_POLICY_EXCLUDED") in reasons
    assert ("book:1","OUT_OF_SCOPE") in reasons
    assert ("missing:1","CHUNK_NOT_FOUND") in reasons
    missing = next(r for r in response.candidateAudit.rejectedCandidates if r.chunkId == "missing:1")
    assert missing.rank is None and missing.scoreType == "INHERITED"


def test_source_failure_remains_failure_and_audit_does_not_leak_requests(adapter):
    service, out, f, _ = adapter
    (f["chunk_path"].parent / f["chunks"][0]["source_path"]).unlink()
    response = service.search_evidence(request(out.name))
    assert response.targetStatuses["LEGAL_PROVISION"].status == "FAILED"
    assert any(r.chunkId == "z:1" and r.reasonCode == "SOURCE_UNVERIFIABLE"
               for r in response.candidateAudit.rejectedCandidates)
    next_response = service.search_evidence(request(out.name,["REFERENCE_CASE"]))
    assert next_response.status == "FOUND" and next_response.candidateAudit.totalRejected == 0


def test_retry_merge_preserves_audit_and_marks_recovered_candidate():
    from src.retrieval.search_snapshot import merge_supplementary
    from src.supervisor.retrieval_evidence import retrieval_request
    from test_search_snapshot import make_job, response, evidence
    req = retrieval_request(make_job(),date(2026,12,11))
    initial = response(req,[evidence("law:a")])
    retry = response(req,[evidence("law:b")])
    collector = CandidateAuditCollector("initial")
    collector.record("law:b","LEGAL_PROVISION","FINAL_SELECTION","SELECTION_NOT_RETAINED")
    initial["candidateAudit"] = collector.finish(set()).model_dump()
    merged = merge_supplementary(initial,retry)
    assert [r["chunkId"] for r in merged["results"]] == ["law:a","law:b"]
    assert merged["candidateAudit"]["rejectedCandidates"][0]["returned"]
    assert not initial["candidateAudit"]["rejectedCandidates"][0]["returned"]

def test_rejected_candidate_keeps_document_title_and_label():
    names = {"doc:PG033:S0033": {"title": "품질인증 현황", "label": "page 33, lines 1-15"}}
    audit = CandidateAuditCollector("r", describe=lambda chunk_id: names.get(chunk_id))
    audit.record("doc:PG033:S0033", "LEGAL_PROVISION", "LEGAL_GUARD", "PRODUCT_CONFLICT")
    audit.record("unknown:1", "LEGAL_PROVISION", "GRAPH_EXPANSION", "CHUNK_NOT_FOUND", source="graph")
    named, unknown = audit.finish(set()).rejectedCandidates
    assert (named.title, named.label) == ("품질인증 현황", "page 33, lines 1-15")
    assert (unknown.title, unknown.label) == (None, None)


def test_name_lookup_failure_keeps_rejection_record():
    def broken(chunk_id):
        raise RuntimeError("x")
    audit = CandidateAuditCollector("r", describe=broken)
    audit.record("a", "LEGAL_PROVISION", "LEGAL_GUARD", "PRODUCT_CONFLICT")
    result = audit.finish(set())
    assert result.totalRejected == 1
    assert result.rejectedCandidates[0].title is None


def test_search_response_names_rejected_candidates(adapter):
    from test_graph_expansion import FakeGraph
    service, out, _, _ = adapter
    service.graph = FakeGraph()
    response = service.search_evidence(request(out.name, ["LEGAL_PROVISION"]))
    expected = service._describer(service._bundle(out.name))("z:1")
    item = next(r for r in response.candidateAudit.rejectedCandidates if r.chunkId == "z:1")
    assert (item.title, item.label) == (expected["title"], expected["label"])