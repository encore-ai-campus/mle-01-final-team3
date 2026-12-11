import { describe, expect, it } from "vitest";
import { mapReviewDetailToDomain } from "./reviewFlowMappers";
import { parseBackendReviewDetail } from "./reviewFlowTypes";

describe("review flow mappers", () => {
  it("preserves v5.3 report metadata and structured evidence in the domain detail", () => {
    const provenance = { documentId: "doc-example", chunkId: "chunk-example", evidenceId: "LAW:chunk-example", sourcePage: 12, sourceSpan: "3~5행", documentVersion: "2026-11판" };
    const candidateAudit = { rejectedCandidates:[{ chunkId:"excluded",target:"LEGAL_PROVISION",stage:"FINAL_SELECTION",
      reasonCode:"SELECTION_NOT_RETAINED",source:"original",rank:6,score:0.01,scoreType:"RRF",returned:false }],
      totalRejected:1,truncated:false,reasonCounts:{SELECTION_NOT_RETAINED:1},coverage:"RETRIEVED_AND_GRAPH_CANDIDATES" };
    const hierarchy = { documentId:"doc-example", targetChunkId:"chunk-example", complete:true, issues:[], nodes:[
      { id:"doc-example", nodeType:"DOCUMENT", label:"식품 법령", documentId:"doc-example", parentId:null },
      { id:"chunk-example", nodeType:"ARTICLE", label:"제8조", article:8, documentId:"doc-example", parentId:"doc-example" },
    ], edges:[{ fromId:"chunk-example", toId:"doc-example", type:"BELONGS_TO_DOCUMENT", direction:"OUTGOING", basis:"CHUNK_METADATA" }] };
    const detail = mapReviewDetailToDomain(parseBackendReviewDetail({
      reviewId: "revw_001", title: "홍삼 광고", productCategory: "HEALTH_FUNCTIONAL_FOOD", recognitionNo: "2023-40", channel: "DETAIL_PAGE", mainIngredients: ["홍삼"], text: "광고 문구",
      author: { userId: "usr_001", name: "마케팅 담당자" }, createdAt: "2026-11-30T10:12:03+09:00", runStatus: "SUCCEEDED", latestRunId: "run_001",
      attachments: [{ attachmentId: "att_001", filename: "근거자료.pdf", size: 123 }],
      report: { runId: "run_001", stage: "AI_SCREENING", version: 3, reviewedText: "광고 문구", decision: "UNSUITABLE", summary: "검토 요약", improvementNote: "표현을 고쳐 주세요.", findings: [{ sentenceId: "s1", text: "광고 문구", decision: "UNSUITABLE", rationale: "근거", violationCode: "3", sources: [{ title: "식품 법령", reference: "제8조", url: null, lawText: "법령 원문", noticeNo: "고시-1", effectiveDate: "2026-01-01", ...provenance, hierarchy }], referenceCases: [{ title: "참고 사례", summary: "시정명령", caseRef: null, caseDate: null, url: null }], alternativeText: null,
        candidateAudit, evidencePaths: [{ originChunkId: "chunk-origin", targetChunkId: "chunk-example", steps: [
          { kind: "SEARCH", id: "bm25", label: "BM25" }, { kind: "CHUNK", id: "chunk-origin", label: "출발 조항", nodeType: "LEGAL_PROVISION" },
          { kind: "RELATION", id: "REFERENCES", label: "인용 조항", fromId: "chunk-origin", toId: "chunk-example", direction: "OUTGOING" },
          { kind: "CHUNK", id: "chunk-example", label: "제8조", nodeType: "LEGAL_PROVISION" },
        ] }] }] },
      previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: ["RUN_RA"],
    }));

    expect(detail.report?.version).toBe(3);
    expect(detail.findings?.[0].candidateAudit?.rejectedCandidates[0]).toMatchObject({chunkId:"excluded",rank:6,score:0.01});
    expect(detail.findings?.[0].evidence[0].hierarchy?.nodes[1].article).toBe(8);
    expect(detail.findings?.[0].evidence[0].hierarchy?.edges[0].fromId).toBe("chunk-example");
    expect(detail.findings?.[0].evidencePaths?.[0].targetChunkId).toBe("chunk-example");
    expect(detail.findings?.[0].evidencePaths?.[0].steps[1].nodeType).toBe("LEGAL_PROVISION");
    expect(detail.findings?.[0].evidencePaths?.[0].steps[2]).toMatchObject({ direction: "OUTGOING", fromId: "chunk-origin", toId: "chunk-example" });
    expect(detail.findings?.[0].evidencePaths?.[0].steps[0].direction).toBeNull();
    expect(detail.recognitionNo).toBe("2023-40");
    expect(detail.attachments).toEqual(["근거자료.pdf"]);
    expect(detail.attachmentFiles).toEqual([{ id: "att_001", name: "근거자료.pdf", size: 123 }]);
    expect(detail.report?.sections).toEqual(expect.arrayContaining([{ label: "심의 차수", value: "3차 심의" }]));
    expect(detail.findings?.[0]).toMatchObject({ violationCode: "3", evidence: [{ label: "식품 법령", source: "제8조", lawText: "법령 원문", noticeNo: "고시-1", effectiveDate: "2026-01-01", ...provenance }], referenceCases: [{ title: "참고 사례" }] });
  });
});
