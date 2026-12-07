import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FixtureProvider } from "../api/fixtureProvider";
import { ApiProvider } from "../api/apiProvider";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import { ReviewDetailPage } from "./ReviewDetailPage";

describe("ReviewDetailPage", () => {
  afterEach(() => vi.unstubAllEnvs());
  it("renders report detail and read-only state", async () => {
    render(<MemoryRouter initialEntries={["/reviews/fixture-review-1"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={new FixtureProvider("LG-17")} />} /></Routes></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "AI 심의 보고서" })).toBeInTheDocument();
    expect(screen.getByText("다른 담당자가 처리했거나 처리 권한이 없습니다.")).toBeInTheDocument();
  });

  it("renders the backend report version and structured action state", async () => {
    vi.stubEnv("VITE_API_BASE_URL", "http://localhost:8000/api/v1");
    const downloadAttachment = vi.fn().mockRejectedValue(new Error("첨부 파일을 조회할 권한이 없습니다."));
    const reviewFlow = {
      downloadAttachment,
      getReview: async () => ({
        reviewId: "revw_001", title: "홍삼 광고", productCategory: "HEALTH_FUNCTIONAL_FOOD", recognitionNo: "2023-40", channel: "DETAIL_PAGE", mainIngredients: ["홍삼"], text: "광고 문구",
        author: { userId: "usr_001", name: "마케팅 담당자" }, createdAt: "2026-11-30T10:12:03+09:00", runStatus: "SUCCEEDED", latestRunId: "run_001",
        attachments: [{ attachmentId: "att_001", filename: "근거자료.pdf", size: 123 }],
        report: { runId: "run_001", stage: "AI_SCREENING", version: 3, reviewedText: "광고 문구", decision: "SUITABLE", summary: "적합", improvementNote: null, findings: [{ sentenceId: "s1", text: "광고 문구", decision: "SUITABLE", rationale: "문제 없음", violationCode: null, sources: [], referenceCases: [], alternativeText: null }] },
        previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: [],
      }),
    } as unknown as ReviewFlowApi;

    render(<MemoryRouter initialEntries={["/reviews/revw_001"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={new ApiProvider({ reviewFlow })} />} /></Routes></MemoryRouter>);

    expect((await screen.findAllByText("3차 심의")).length).toBeGreaterThan(0);
    expect(screen.getByText(/2023-40/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "근거자료.pdf" }));
    expect(downloadAttachment).toHaveBeenCalledWith("att_001");
    expect(await screen.findByRole("alert")).toHaveTextContent("첨부 파일을 조회할 권한이 없습니다.");
    expect(screen.queryByRole("button", { name: "법무팀 검토 요청" })).not.toBeInTheDocument();
  });

  it("polls a recommendation run after the backend accepts the action", async () => {
    const user = userEvent.setup();
    const detail = {
      reviewId: "revw_002", title: "부적합 광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "기능성 문구",
      author: { userId: "usr_001", name: "마케팅 담당자" }, createdAt: "2026-11-30T10:12:03+09:00", runStatus: "SUCCEEDED", latestRunId: "run_001",
      report: { runId: "run_001", stage: "AI_SCREENING", version: 1, reviewedText: "기능성 문구", decision: "UNSUITABLE", summary: "부적합", improvementNote: null, findings: [{ sentenceId: "s1", text: "기능성 문구", decision: "UNSUITABLE", rationale: "근거", violationCode: "3", sources: [{ title: "법령", reference: "제8조", url: null, lawText: null, noticeNo: null, effectiveDate: null }], referenceCases: [], alternativeText: null }] },
      previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: ["RUN_RA"],
    };
    const getRun = vi.fn().mockResolvedValue({ reviewId: "revw_002", runId: "run_ra", stage: "RA_SUGGEST", runStatus: "SUCCEEDED", attempt: 1, updatedAt: "2026-11-30T10:12:04+09:00", startedAt: "2026-11-30T10:12:03+09:00", finishedAt: "2026-11-30T10:12:04+09:00", error: null });
    const requestRecommendation = vi.fn().mockResolvedValue({ reviewId: "revw_002", runId: "run_ra", stage: "RA_SUGGEST", runStatus: "QUEUED", location: null });
    const reviewFlow = { getReview: vi.fn().mockResolvedValue(detail), requestRecommendation, getRun } as unknown as ReviewFlowApi;

    render(<MemoryRouter initialEntries={["/reviews/revw_002"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={new ApiProvider({ reviewFlow })} />} /></Routes></MemoryRouter>);
    await user.click(await screen.findByRole("button", { name: "AI 추천 요청" }));

    expect(requestRecommendation).toHaveBeenCalledWith("revw_002");
    expect(getRun).toHaveBeenCalledWith("run_ra");
  });

  it("refreshes allowed actions when a pending run fails", async () => {
    const base = {
      reviewId: "revw_003", title: "대기 광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "광고 문구",
      author: { userId: "usr_001", name: "담당자" }, createdAt: "2026-12-07T10:00:00+09:00", latestRunId: "run_003",
      report: null, previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null,
    };
    const getReview = vi.fn()
      .mockResolvedValueOnce({ ...base, runStatus: "RUNNING", allowedActions: [] })
      .mockResolvedValue({ ...base, runStatus: "FAILED", allowedActions: ["RETRY_RUN"] });
    const getRun = vi.fn().mockResolvedValue({ reviewId: "revw_003", runId: "run_003", stage: "AI_SCREENING", runStatus: "FAILED", error: { code: "RUN_TIMEOUT", message: "검토 시간이 초과되었습니다.", retryable: true } });
    const provider = new ApiProvider({ reviewFlow: { getReview, getRun } as unknown as ReviewFlowApi });
    render(<MemoryRouter initialEntries={["/reviews/revw_003"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={provider} workflowRole="marketing" />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("검토 시간이 초과되었습니다.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "다시 검토" })).toBeInTheDocument();
  });
});
