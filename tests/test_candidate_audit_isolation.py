"""Optional diagnostics must never replace a valid search/judgment with failure (CI only)."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.retrieval.candidate_audit import CandidateAudit, CandidateAuditCollector
from src.retrieval.search_snapshot import merge_supplementary, response_json
from src.supervisor.fixed_review import FixedSearchResult, Prediction, evaluate_search
from src.supervisor.review_jobs import ReviewJob
from test_evidence_contract import adapter, request  # noqa: F401


def broken(*args, **kwargs):
    raise RuntimeError("injected audit failure")


@pytest.mark.parametrize("operation", ["_record", "_removed", "_finish"])
def test_collection_failure_does_not_change_search(adapter, monkeypatch, caplog, operation):
    service, out, _, _ = adapter
    req = request(out.name)
    before = service.search_evidence(req).model_dump(mode="json", exclude={"candidateAudit"})
    monkeypatch.setattr(CandidateAuditCollector, operation, broken)
    if operation == "_record":
        CandidateAuditCollector().record("x","LEGAL_PROVISION","FINAL_SELECTION","SELECTION_NOT_RETAINED")
    after = service.search_evidence(req).model_dump(mode="json", exclude={"candidateAudit"})
    assert after == before
    assert "candidate audit failed" in caplog.text


def test_bad_candidate_validation_and_hit_properties_are_nonfatal(caplog):
    audit = CandidateAuditCollector()
    audit.record("a", "INVALID", "LEGAL_GUARD", "PRODUCT_CONFLICT")
    class BadHit:
        @property
        def rank(self):
            raise RuntimeError("bad rank")
    audit.record("b", "LEGAL_PROVISION", "LEGAL_GUARD", "PRODUCT_CONFLICT", hit=BadHit())
    audit.removed([SimpleNamespace()], [], "LEGAL_PROVISION", "FINAL_SELECTION", "SELECTION_NOT_RETAINED")
    assert audit.finish(set()).totalRejected == 0
    assert "candidate audit failed" in caplog.text


@pytest.mark.parametrize("bad_audit", [{"rejectedCandidates": "invalid"}, {"totalRejected": 7}, object()])
def test_bad_optional_record_preserves_judgment(bad_audit, caplog):
    snapshot = json.loads(Path("data/agent_contract/natural_honey_fixed_evidence.json").read_text(encoding="utf-8"))
    job = ReviewJob.model_validate({"schemaVersion":"1.0", "reviewId":"r", "runId":"run",
        "stage":"AI_SCREENING", "channel":"DETAIL_PAGE", **snapshot["request"]})
    base = FixedSearchResult.model_validate(snapshot)
    law = next(e for e in base.results if e.evidence_type == "LEGAL_PROVISION" and e.citation)
    judge = lambda *args: Prediction(sentenceId="s1", decision="SUITABLE", violationCode=None,
        rationale="근거 확인", evidenceIds=[law.result_id], caseIds=[])
    before = evaluate_search(job, base, judge)
    snapshot["candidateAudit"] = bad_audit
    after = evaluate_search(job, FixedSearchResult.model_validate(snapshot), judge)
    assert after == before and after["runStatus"] == "SUCCEEDED"
    assert "candidate audit failed" in caplog.text


def test_audit_serialization_failure_preserves_search_and_judgment(adapter, monkeypatch, caplog):
    service, out, _, _ = adapter
    response = service.search_evidence(request(out.name))
    expected = response.model_dump(mode="json", exclude={"candidateAudit"})
    monkeypatch.setattr(CandidateAudit, "model_dump", broken)
    wire = response_json(response)
    assert wire.pop("candidateAudit") is None
    assert wire == expected
    assert "candidate audit failed" in caplog.text


def test_broken_audit_merge_preserves_evidence():
    from datetime import date
    from src.supervisor.retrieval_evidence import retrieval_request
    from test_search_snapshot import make_job, response, evidence
    req = retrieval_request(make_job(), date(2026,12,11))
    initial, retry = response(req,[evidence("law:a")]), response(req,[evidence("law:b")])
    expected = merge_supplementary(initial,retry)
    initial["candidateAudit"] = {"rejectedCandidates":[], "reasonCounts":None}
    actual = merge_supplementary(initial,retry)
    actual.pop("candidateAudit",None)
    assert actual == expected


def test_real_evidence_error_is_still_rejected():
    from src.supervisor.retrieval_evidence import RetrievalResponse
    with pytest.raises(ValueError):
        RetrievalResponse.model_validate({"candidateAudit": {"bad": True}})


def test_invalid_retrieval_audit_does_not_fail_primary_validation(adapter,caplog):
    from src.supervisor.retrieval_evidence import RetrievalResponse
    service, out, _, _ = adapter
    wire = response_json(service.search_evidence(request(out.name)))
    baseline = RetrievalResponse.model_validate(wire).model_dump(exclude={"candidate_audit"})
    wire["candidateAudit"] = {"rejectedCandidates":"bad"}
    actual = RetrievalResponse.model_validate(wire)
    assert actual.candidate_audit is None
    assert actual.model_dump(exclude={"candidate_audit"}) == baseline
    assert "candidate audit failed" in caplog.text


def test_report_serialization_failure_keeps_success(monkeypatch,caplog):
    snapshot = json.loads(Path("data/agent_contract/natural_honey_fixed_evidence.json").read_text(encoding="utf-8"))
    search = FixedSearchResult.model_validate(snapshot)
    job = ReviewJob.model_validate({"schemaVersion":"1.0", "reviewId":"r", "runId":"run",
        "stage":"AI_SCREENING", "channel":"DETAIL_PAGE", **snapshot["request"]})
    law = next(e for e in search.results if e.evidence_type == "LEGAL_PROVISION" and e.citation)
    judge = lambda *args: Prediction(sentenceId="s1",decision="SUITABLE",violationCode=None,
        rationale="근거 확인",evidenceIds=[law.result_id],caseIds=[])
    expected = evaluate_search(job,search,judge)
    search.candidate_audit = CandidateAuditCollector().finish(set())
    monkeypatch.setattr(CandidateAudit,"model_dump",broken)
    assert evaluate_search(job,search,judge) == expected
    assert "candidate audit failed" in caplog.text


def test_failed_log_handler_does_not_interrupt_search(monkeypatch):
    import src.retrieval.audit_safety as safety
    monkeypatch.setattr(safety,"logging",SimpleNamespace(getLogger=lambda *args:SimpleNamespace(warning=broken)))
    audit = CandidateAuditCollector()
    audit.record("a","INVALID","LEGAL_GUARD","PRODUCT_CONFLICT")
    assert audit.finish(set()).totalRejected == 0


def test_unserializable_raw_audit_is_dropped_before_copy():
    class BadAudit:
        def __deepcopy__(self,memo):
            raise RuntimeError("cannot copy")
    assert response_json({"results":[1],"candidateAudit":BadAudit()}) == {"results":[1],"candidateAudit":None}
