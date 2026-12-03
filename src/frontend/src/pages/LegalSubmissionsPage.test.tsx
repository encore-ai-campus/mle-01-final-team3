import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiProvider } from "../api/apiProvider";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import { LegalSubmissionsPage } from "./LegalSubmissionsPage";

describe("LegalSubmissionsPage", () => {
  afterEach(() => vi.unstubAllEnvs());
  it("keeps the submission list area when the API request fails", async () => {
    const reviewFlow = { listLegalSubmissions: vi.fn().mockRejectedValue(new TypeError("Failed to fetch")) } as unknown as ReviewFlowApi;
    render(<MemoryRouter><LegalSubmissionsPage provider={new ApiProvider({ reviewFlow })} /></MemoryRouter>);

    expect(await screen.findByText("데이터를 불러오지 못했습니다.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "제출 목록" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  });

  it("shows a downloadable review attachment in legal detail", async () => {
    vi.stubEnv("VITE_API_BASE_URL", "http://localhost:8000/api/v1");
    const reviewFlow = { getLegalSubmission: vi.fn().mockResolvedValue({
      submissionId: "sub_001", reviewId: "revw_001", title: "홍삼 광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "광고 문구",
      attachments: [{ attachmentId: "att_001", filename: "법무참고.pdf", size: 321 }],
      sender: null, sentAt: "2026-11-30T10:12:03+09:00", reportRunId: "run_001", stage: "AI_SCREENING", decision: "SUITABLE",
      report: { runId: "run_001", stage: "AI_SCREENING", version: 1, reviewedText: "광고 문구", decision: "SUITABLE", summary: "적합", improvementNote: null, findings: [] },
      legalStatus: "PENDING", reviewer: null, startedAt: null, decidedAt: null, reason: null, allowedActions: [],
    }) } as unknown as ReviewFlowApi;

    render(<MemoryRouter initialEntries={["/legal-submissions/sub_001"]}><Routes><Route path="/legal-submissions/:submissionId" element={<LegalSubmissionsPage provider={new ApiProvider({ reviewFlow })} />} /></Routes></MemoryRouter>);

    expect(await screen.findByRole("link", { name: "법무참고.pdf" })).toHaveAttribute("href", "http://localhost:8000/api/v1/attachments/att_001");
  });
});
