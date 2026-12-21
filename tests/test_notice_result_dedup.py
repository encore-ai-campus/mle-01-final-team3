from src.retrieval.evidence_contract import Evidence
from src.retrieval.search_evidence import _merge_verified_notice_duplicates


def evidence(doc, text="같은 본문", status="SCHEDULED"):
    return Evidence(evidenceType="LEGAL_PROVISION", documentId=doc, chunkId=f"{doc}:PG023:S0134",
        documentTitle="식품등의 표시기준", documentVersion=None, citation=None, quote=text,
        quoteStartOffset=0, quoteEndOffset=len(text), source={"path": "x", "url": None, "page": 1, "span": None},
        effectiveFrom="2028-01-01", effectiveTo=None, temporalStatus=status, applicability="UNVERIFIED",
        conditions=[], score={"retrieval": 1.0, "rerank": None})


def test_duplicate_requires_correspondence_content_and_status():
    a = evidence("5840bab5b8cfa0a8")
    b = evidence("459be586daf265c7", "같은  본문")
    merged = _merge_verified_notice_duplicates([a, b])
    assert len(merged) == 1 and merged[0].supportingSources[0].chunkId == b.chunkId
    assert len(_merge_verified_notice_duplicates([a, evidence(b.documentId, "다른 본문")])) == 2
    assert len(_merge_verified_notice_duplicates([a, evidence(b.documentId, status="UNKNOWN")])) == 2
