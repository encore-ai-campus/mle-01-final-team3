import json
import sys
from pathlib import Path

import pytest

from src.retrieval.evidence_paths import EvidencePath, PathStep
from src.supervisor.fixed_review import FixedSearchResult, Prediction, _report
from src.supervisor.review_jobs import ReviewJob


def test_extending_reference_path_keeps_original_seed():
    from types import SimpleNamespace
    from src.retrieval.evidence_paths import pair_path
    start = EvidencePath(originChunkId="a", targetChunkId="b", steps=[
        PathStep(kind="CHUNK", id="a", label="첫 근거"),
        PathStep(kind="RELATION", id="REFERENCES", label="인용"),
        PathStep(kind="CHUNK", id="b", label="인용 조항")])
    origin = SimpleNamespace(chunkId="b", evidencePaths=[start])
    target = SimpleNamespace(chunkId="c", documentTitle="법률", citation="제8조")
    path = pair_path(origin, target, "3")
    assert path.originChunkId == "a"
    assert path.targetChunkId == "c"


def test_paths_only_for_cited_sources_survive_agent_backend_json():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/backend"))
    from app.reviews.schemas import ReportBody
    snapshot = json.loads(Path("data/agent_contract/natural_honey_fixed_evidence.json").read_text(encoding="utf-8"))
    evidence = FixedSearchResult.model_validate(snapshot)
    laws = [x for x in evidence.results if x.evidence_type == "LEGAL_PROVISION" and x.citation]
    for item in laws:
        item.evidence_paths = [EvidencePath(originChunkId=item.chunk_id, targetChunkId=item.chunk_id,
            steps=[PathStep(kind="SEARCH", id="bm25", label="BM25"),
                   PathStep(kind="CHUNK", id=item.chunk_id, label=item.citation)])]
    from src.retrieval.evidence_hierarchy import EvidenceHierarchy, HierarchyNode, HierarchyEdge
    doc, cid = laws[0].document_id, laws[0].chunk_id
    laws[0].hierarchy = EvidenceHierarchy(documentId=doc,targetChunkId=cid,complete=True,
        nodes=[HierarchyNode(id=doc,nodeType="DOCUMENT",label="법령",documentId=doc),
               HierarchyNode(id=cid,nodeType="ITEM",label="제8조제1항제3호",documentId=doc,
                             parentId=doc,article=8,paragraph=1,item=3)],
        edges=[HierarchyEdge(type="BELONGS_TO_DOCUMENT",fromId=cid,toId=doc)])
    job = ReviewJob.model_validate({"schemaVersion":"1.0", "reviewId":"r", "runId":"run",
        "stage":"AI_SCREENING", "channel":"DETAIL_PAGE", **snapshot["request"]})
    prediction = Prediction(sentenceId="s1", decision="SUITABLE", violationCode=None,
                            rationale="근거 확인", evidenceIds=[laws[0].result_id], caseIds=[])
    report = _report(job, prediction, evidence.results)
    assert len(report["findings"][0]["evidencePaths"]) == 1
    wire = ReportBody.model_validate(report).model_dump(by_alias=True)
    assert wire["findings"][0]["evidencePaths"][0]["targetChunkId"] == laws[0].chunk_id
    assert wire["findings"][0]["sources"][0]["hierarchy"]["nodes"][-1]["item"] == 3
    assert json.loads(json.dumps(wire))["findings"][0]["evidencePaths"] == report["findings"][0]["evidencePaths"]


def test_backend_rejects_wrong_relation_direction():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/backend"))
    from app.reviews.schemas import EvidencePath as BackendPath
    with pytest.raises(ValueError, match="endpoints"):
        BackendPath.model_validate({"originChunkId":"a","targetChunkId":"b","steps":[
            {"kind":"CHUNK","id":"a","label":"조항"},
            {"kind":"RELATION","id":"REFERENCES","label":"인용","fromId":"a","toId":"b","direction":"INCOMING"},
            {"kind":"CHUNK","id":"b","label":"조항"}]})


def test_backend_rejects_paths_not_ending_at_cited_source():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/backend"))
    from app.reviews.schemas import Finding
    with pytest.raises(ValueError, match="path"):
        Finding.model_validate({"sentenceId":"s1", "text":"광고", "decision":"SUITABLE", "rationale":"근거",
            "sources":[], "referenceCases":[], "evidencePaths":[{"originChunkId":"a", "targetChunkId":"b",
            "steps":[{"kind":"SEARCH", "id":"bm25", "label":"BM25"}, {"kind":"CHUNK", "id":"b", "label":"조항"}]}]})


def test_candidate_audit_reaches_report_without_entering_model_prompt():
    from src.retrieval.candidate_audit import CandidateAuditCollector
    from src.supervisor.fixed_review import evaluate_search, model_messages
    snapshot = json.loads(Path("data/agent_contract/natural_honey_fixed_evidence.json").read_text(encoding="utf-8"))
    search = FixedSearchResult.model_validate(snapshot)
    before = model_messages(snapshot["request"]["text"],snapshot["request"]["productCategory"],search)
    audit = CandidateAuditCollector("request-a")
    audit.record("not-returned","LEGAL_PROVISION","FINAL_SELECTION","SELECTION_NOT_RETAINED")
    search.candidate_audit = audit.finish(set())
    assert model_messages(snapshot["request"]["text"],snapshot["request"]["productCategory"],search) == before
    job = ReviewJob.model_validate({"schemaVersion":"1.0","reviewId":"r","runId":"run","stage":"AI_SCREENING",
                                   "channel":"DETAIL_PAGE",**snapshot["request"]})
    law = next(e for e in search.results if e.evidence_type == "LEGAL_PROVISION" and e.citation)
    output = evaluate_search(job,search,lambda *args:Prediction(sentenceId="s1",decision="SUITABLE",violationCode=None,
        rationale="근거 확인",evidenceIds=[law.result_id],caseIds=[]))
    assert output["report"]["findings"][0]["candidateAudit"]["rejectedCandidates"][0]["chunkId"] == "not-returned"
