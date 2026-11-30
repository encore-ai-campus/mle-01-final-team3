import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { FixtureProvider } from "../api/fixtureProvider";
import { ApiProvider } from "../api/apiProvider";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import { ReviewDetailPage } from "./ReviewDetailPage";

describe("ReviewDetailPage", () => {
  it("renders report detail and read-only state", async () => {
    render(<MemoryRouter initialEntries={["/reviews/fixture-review-1"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={new FixtureProvider("LG-17")} />} /></Routes></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "검토 보고서" })).toBeInTheDocument();
    expect(screen.getByText("다른 담당자가 처리했거나 처리 권한이 없습니다.")).toBeInTheDocument();
  });

  it("renders the backend report version and structured action state", async () => {
    const reviewFlow = {
      getReview: async () => ({
        reviewId: "revw_001", title: "홍삼 광고", productCategory: "GENERAL_FOOD", channel: "DETAIL_PAGE", mainIngredients: ["홍삼"], text: "광고 문구",
        author: { userId: "usr_001", name: "마케팅 담당자" }, createdAt: "2026-11-30T10:12:03+09:00", runStatus: "SUCCEEDED", latestRunId: "run_001",
        report: { runId: "run_001", stage: "AI_SCREENING", version: 3, reviewedText: "광고 문구", decision: "SUITABLE", summary: "적합", improvementNote: null, findings: [{ sentenceId: "s1", text: "광고 문구", decision: "SUITABLE", rationale: "문제 없음", violationCode: null, sources: [], referenceCases: [], alternativeText: null }] },
        previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: [],
      }),
    } as unknown as ReviewFlowApi;

    render(<MemoryRouter initialEntries={["/reviews/revw_001"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={new ApiProvider({ reviewFlow })} />} /></Routes></MemoryRouter>);

    expect(await screen.findByText("3차 심의")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "법무팀 검토 요청" })).not.toBeInTheDocument();
  });
});
