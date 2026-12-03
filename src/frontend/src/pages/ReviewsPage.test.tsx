import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider } from "../api/apiProvider";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import { FixtureProvider } from "../api/fixtureProvider";
import { ReviewsPage } from "./ReviewsPage";

describe("ReviewsPage", () => {
  it("renders review rows and synchronizes filters", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ReviewsPage provider={new FixtureProvider("LG-8")} /></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "검토함" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "광고명" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "작성자" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "분류" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "상태" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "전송일" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "상세 보기" }).length).toBeGreaterThan(0);
    expect(screen.getAllByText("[마케팅]검토 완료(부적합)").length).toBeGreaterThan(0);
    expect(screen.getAllByText("부적합").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("link", { name: "수정" })[0]).toHaveAttribute("href", expect.stringContaining("edit=true"));
    await user.selectOptions(screen.getByLabelText("처리 상태"), "legal-in-progress");
    expect(screen.getByLabelText("처리 상태")).toHaveValue("legal-in-progress");
  });

  it("renders the provider empty state", async () => {
    render(<MemoryRouter><ReviewsPage provider={new FixtureProvider("LG-9")} /></MemoryRouter>);
    expect(await screen.findByText("조건에 맞는 검토 보고서가 없습니다.")).toBeInTheDocument();
  });

  it("keeps the review list area when the API request fails", async () => {
    const reviewFlow = { listReviews: vi.fn().mockRejectedValue(new TypeError("Failed to fetch")) } as unknown as ReviewFlowApi;
    render(<MemoryRouter><ReviewsPage provider={new ApiProvider({ reviewFlow })} /></MemoryRouter>);

    expect(await screen.findByText("데이터를 불러오지 못했습니다.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "검토 목록" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  });

  it("offers an explicit demo report entry when the API is not configured", async () => {
    render(<MemoryRouter><ReviewsPage provider={new ApiProvider()} /></MemoryRouter>);
    expect(await screen.findByText(/검증된 API 연결이 설정되지 않았습니다/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "데모 보고서 확인" })).toHaveAttribute("href", "/reviews?demo=true");
  });

  it("shows the new marketing and legal status labels in the list filter", async () => {
    render(<MemoryRouter><ReviewsPage provider={new FixtureProvider("LG-1")} /></MemoryRouter>);

    expect(await screen.findByRole("option", { name: "[마케팅]검토 완료(부적합)" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "[마케팅]검토 완료(적합)" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "[법무]검토 대기" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "[법무]검토 중" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "[법무]검토 완료(적합)" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "[법무]검토 완료(부적합)" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "[법무]검토 완료(보완 필요)" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "[법무]검토 완료(진행 가능)" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "[마케팅]심의 취소" })).toBeInTheDocument();
  });

  it("moves to the next backend cursor page", async () => {
    const user = userEvent.setup();
    const listReviews = vi.fn()
      .mockResolvedValueOnce({ items: [{ reviewId: "rev-1", title: "첫 페이지", version: 1, productCategory: "GENERAL_FOOD", author: null, stage: "AI_SCREENING", decision: "SUITABLE", result: "SUITABLE", runStatus: "SUCCEEDED", latestRunId: null, reportRunId: "run-1", legalStatus: "NOT_SENT", submissionId: null, closeType: null, createdAt: "2026-11-30", updatedAt: "2026-11-30", sentAt: null, decidedAt: null, closedAt: null, allowedActions: [] }], nextCursor: "cursor-2" })
      .mockResolvedValueOnce({ items: [], nextCursor: null });
    const reviewFlow = { listReviews } as unknown as ReviewFlowApi;
    render(<MemoryRouter><ReviewsPage provider={new ApiProvider({ reviewFlow })} /></MemoryRouter>);

    expect(await screen.findByText("첫 페이지")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "다음 페이지" }));
    expect(await screen.findByText("검토함")).toBeInTheDocument();
    expect(listReviews).toHaveBeenNthCalledWith(2, expect.objectContaining({ cursor: "cursor-2" }));
  });
});
