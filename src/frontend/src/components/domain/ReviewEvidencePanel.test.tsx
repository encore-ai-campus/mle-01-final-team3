import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ReviewEvidencePanel } from "./ReviewEvidencePanel";
import type { CheckFinding, ReviewDetail } from "../../types/domain";

describe("ReviewEvidencePanel", () => {
  it("shows violation code, law details, and reference cases while omitting null fields", () => {
    const finding = {
      id: "s1",
      severity: "violation-suspected",
      phrase: "면역력 개선",
      reason: "일반식품 기능성 표현",
      allowedCopy: null,
      alternatives: [],
      violationCode: "3",
      evidence: [{ label: "식품 법령", source: "제8조 제1항", href: null, lawText: "법령 원문", noticeNo: null, effectiveDate: null }],
      referenceCases: [{ title: "참고 사례", summary: "시정명령", caseRef: null, caseDate: null, url: null }],
    } satisfies CheckFinding;

    render(<ReviewEvidencePanel detail={{ findings: [finding] } as unknown as ReviewDetail} />);

    expect(screen.getByText("위반 유형: 3")).toBeInTheDocument();
    expect(screen.getByText("법령 원문")).toBeInTheDocument();
    expect(screen.getAllByText("참고 사례").length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText("고시 번호")).not.toBeInTheDocument();
  });
});
