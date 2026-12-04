import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider } from "../api/apiProvider";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import type { DataProvider } from "../types/api";
import { FixtureProvider } from "../api/fixtureProvider";
import { ReviewsPage } from "./ReviewsPage";

function renderReviews(provider: DataProvider, path = "/reviews") {
  return render(<MemoryRouter initialEntries={[path]}><Routes><Route path="/reviews" element={<ReviewsPage provider={provider} />} /></Routes></MemoryRouter>);
}

function backendItem(index: number) {
  return {
    reviewId: `rev-${index}`, title: `광고 ${index}`, version: 1, productCategory: "GENERAL_FOOD",
    author: { userId: "marketer-1", name: index === 10 ? "홍길동" : "마케터" },
    stage: "AI_SCREENING", decision: index === 10 ? "UNSUITABLE" : "SUITABLE",
    result: index === 10 ? "UNSUITABLE" : "SUITABLE", runStatus: "SUCCEEDED",
    latestRunId: null, reportRunId: "run-1", legalStatus: "NOT_SENT", submissionId: null,
    closeType: null, createdAt: "2026-11-30", updatedAt: "2026-11-30", sentAt: null,
    decidedAt: null, closedAt: null, allowedActions: [],
  };
}

describe("ReviewsPage", () => {
  it("uses the shared inbox columns and preserves marketing detail and edit actions", async () => {
    renderReviews(new FixtureProvider("LG-8"));
    expect(await screen.findByRole("columnheader", { name: "보고서" })).toBeInTheDocument();
    for (const heading of ["AI 판정", "처리 상태", "담당자", "접수일", "처리일"]) {
      expect(screen.getByRole("columnheader", { name: heading })).toBeInTheDocument();
    }
    expect(screen.getByRole("textbox", { name: "보고서명 또는 작성자 검색" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "결과 보기" }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("link", { name: "수정" })[0]).toHaveAttribute("href", expect.stringContaining("edit=true"));
  });

  it("keeps the shared inbox frame visible when the API fails", async () => {
    const reviewFlow = { listReviews: vi.fn().mockRejectedValue(new TypeError("Failed to fetch")) } as unknown as ReviewFlowApi;
    renderReviews(new ApiProvider({ reviewFlow }));
    expect(await screen.findByText("데이터를 불러오지 못했습니다.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "보고서 목록" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  });

  it("offers the demo report entry when the API is not configured", async () => {
    renderReviews(new ApiProvider());
    expect(await screen.findByText(/검증된 API 연결이 설정되지 않았습니다/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "데모 보고서 확인" })).toHaveAttribute("href", "/reviews?demo=true");
  });

  it("loads all cursor pages, searches by author, and paginates the same table", async () => {
    const listReviews = vi.fn()
      .mockResolvedValueOnce({ items: Array.from({ length: 10 }, (_, index) => backendItem(index)), nextCursor: "cursor-2" })
      .mockResolvedValueOnce({ items: [backendItem(10)], nextCursor: null });
    const reviewFlow = { listReviews } as unknown as ReviewFlowApi;
    renderReviews(new ApiProvider({ reviewFlow }));
    const user = userEvent.setup();
    expect(await screen.findAllByRole("link", { name: "결과 보기" })).toHaveLength(10);
    await waitFor(() => expect(listReviews).toHaveBeenNthCalledWith(2, expect.objectContaining({ cursor: "cursor-2" })));
    expect(screen.getByText("1 / 2")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "다음" }));
    expect(screen.getByText("광고 10")).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "보고서명 또는 작성자 검색" }), "홍길동");
    expect(screen.getByText("광고 10")).toBeInTheDocument();
    expect(screen.queryByText("광고 0")).not.toBeInTheDocument();
    await user.selectOptions(screen.getByRole("combobox", { name: "AI 판정" }), "SUITABLE");
    expect(screen.getByText("검토할 보고서가 없습니다.")).toBeInTheDocument();
  });

  it("applies a dashboard action filter to the marketing list API", async () => {
    const listReviews = vi.fn().mockResolvedValue({ items: [], nextCursor: null });
    renderReviews(new ApiProvider({ reviewFlow: { listReviews } as unknown as ReviewFlowApi }), "/reviews?action=RECHECK_SUGGESTION");
    await waitFor(() => expect(listReviews).toHaveBeenCalledWith(expect.objectContaining({ action: "RECHECK_SUGGESTION" })));
  });
});
