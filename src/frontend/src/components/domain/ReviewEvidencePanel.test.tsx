import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ReviewEvidencePanel } from "./ReviewEvidencePanel";
import type { CheckFinding, ReviewDetail } from "../../types/domain";

describe("ReviewEvidencePanel", () => {
  it("renders observed paths with chunk identities and hides them on old reports", () => {
    const finding = { id: "s1", severity: "safe", phrase: "광고", reason: "근거", allowedCopy: null,
      alternatives: [], evidence: [], evidencePaths: [{ originChunkId: "a", targetChunkId: "b", steps: [
        { kind: "SEARCH", id: "bm25", label: "BM25" },
        { kind: "CHUNK", id: "a", label: "별표 1" },
        { kind: "RELATION", id: "DEFINED_BY", label: "← 정의 조항" },
        { kind: "VIOLATION_TYPE", id: "3", label: "위반 유형 3" },
        { kind: "RELATION", id: "DEFINED_BY", label: "정의 조항 →" },
        { kind: "CHUNK", id: "b", label: "법 제8조" },
      ] }] } satisfies CheckFinding;
    const view = render(<ReviewEvidencePanel detail={{ findings: [finding] } as unknown as ReviewDetail} />);
    expect(screen.getByRole("list", { name: "근거 탐색 경로" })).toHaveTextContent("위반 유형 3");
    expect(screen.getByTitle("a")).toHaveTextContent("별표 1");
    view.rerender(<ReviewEvidencePanel detail={{ findings: [{ ...finding, evidencePaths: [] }] } as unknown as ReviewDetail} />);
    expect(screen.queryByRole("list", { name: "근거 탐색 경로" })).not.toBeInTheDocument();
  });
  it("shows violation code, law details, and reference cases while omitting null fields", () => {
    const finding = {
      id: "s1",
      severity: "violation-suspected",
      phrase: "면역력 개선",
      reason: "일반식품 기능성 표현",
      allowedCopy: null,
      alternatives: [],
      violationCode: "3",
      evidence: [
        { label: "식품 법령", source: "제8조 제1항", href: null, lawText: "법령 원문", noticeNo: null, effectiveDate: null },
        { label: "고시", source: "별표 1", href: "https://example.invalid/law", sourcePage: 12, sourceSpan: "3~5행", documentVersion: "2026-11판" },
      ],
      referenceCases: [{ title: "참고 사례", summary: "시정명령", caseRef: null, caseDate: null, url: null }],
    } satisfies CheckFinding;

    render(<ReviewEvidencePanel detail={{ findings: [finding] } as unknown as ReviewDetail} />);

    expect(screen.getByText("위반 유형: 3")).toBeInTheDocument();
    expect(screen.getByText("법령 원문")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "고시" })).toHaveAttribute("href", "https://example.invalid/law");
    expect(screen.getByText("페이지: 12")).toBeInTheDocument();
    expect(screen.getByText("원문 위치: 3~5행")).toBeInTheDocument();
    expect(screen.getByText("문서 버전: 2026-11판")).toBeInTheDocument();
    expect(screen.getAllByText("참고 사례").length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText("고시 번호")).not.toBeInTheDocument();
  });
});
