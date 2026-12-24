import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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
  it("shows the marketing review columns and report links", async () => {
    renderReviews(new FixtureProvider("LG-8"));
    expect(await screen.findByRole("columnheader", { name: "제품명" })).toBeInTheDocument();
    for (const heading of ["작성자", "분류", "검토 단계", "진행 상태", "요청일"]) {
      expect(screen.getByRole("columnheader", { name: heading })).toBeInTheDocument();
    }
    expect(screen.getByRole("textbox", { name: "제품명 검색" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "결과 보기" }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("link", { name: "수정" })).not.toBeInTheDocument();
  });

  it("filters on every keystroke, even while Korean is still being composed", async () => {
    const listReviews = vi.fn().mockResolvedValue({ items: [backendItem(1), backendItem(10)], nextCursor: null });
    renderReviews(new ApiProvider({ reviewFlow: { listReviews } as unknown as ReviewFlowApi }));
    expect(await screen.findAllByRole("link", { name: "결과 보기" })).toHaveLength(2);
    const search = screen.getByRole("textbox", { name: "제품명 검색" });
    fireEvent.compositionStart(search);
    fireEvent.change(search, { target: { value: "ㅎ" } });
    expect(screen.getByText("광고 10")).toBeInTheDocument();
    expect(screen.queryByText("광고 1")).not.toBeInTheDocument();
    fireEvent.change(search, { target: { value: "홍길동" } });
    fireEvent.compositionEnd(search);
    expect(search).toHaveValue("홍길동");
    expect(screen.getByText("광고 10")).toBeInTheDocument();
    expect(screen.queryByText("광고 1")).not.toBeInTheDocument();
    const menu = (name: string) => screen.getByRole("combobox", { name }).closest(".select-menu");
    expect(menu("작성자")?.previousElementSibling).toBe(menu("검토 단계"));
  });

  it("keeps the shared inbox frame visible when the API fails", async () => {
    const reviewFlow = { listReviews: vi.fn().mockRejectedValue(new TypeError("Failed to fetch")) } as unknown as ReviewFlowApi;
    renderReviews(new ApiProvider({ reviewFlow }));
    expect(await screen.findByText("데이터를 불러오지 못했습니다.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "보고서 목록" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  });

  it("reloads the visible inbox after a new notification signal", async () => {
    const listReviews = vi.fn().mockResolvedValue({ items: [backendItem(1)], nextCursor: null });
    renderReviews(new ApiProvider({ reviewFlow: { listReviews } as unknown as ReviewFlowApi }));
    expect(await screen.findByText("광고 1")).toBeInTheDocument();
    listReviews.mockResolvedValue({ items: [backendItem(1), backendItem(2)], nextCursor: null });
    window.dispatchEvent(new Event("review-inbox-refresh"));
    expect(await screen.findByText("광고 2")).toBeInTheDocument();
    expect(listReviews).toHaveBeenCalledTimes(2);
  });

  it("offers the demo report entry when the API is not configured", async () => {
    renderReviews(new ApiProvider());
    expect(await screen.findByText(/검증된 API 연결이 설정되지 않았습니다/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "데모 보고서 확인" })).toHaveAttribute("href", "/reviews?demo=true");
  });

  it("loads all cursor pages, searches by author, and paginates the same table", async () => {
    const listReviews = vi.fn().mockImplementation(async (query: { cursor?: string }) => query.cursor
      ? { items: [backendItem(10)], nextCursor: null }
      : { items: Array.from({ length: 10 }, (_, index) => backendItem(index)), nextCursor: "cursor-2" });
    const reviewFlow = { listReviews } as unknown as ReviewFlowApi;
    renderReviews(new ApiProvider({ reviewFlow }));
    const user = userEvent.setup();
    expect(await screen.findAllByRole("link", { name: "결과 보기" })).toHaveLength(10);
    await waitFor(() => expect(listReviews).toHaveBeenNthCalledWith(2, expect.objectContaining({ cursor: "cursor-2" })));
    expect(screen.getByRole("button", { name: "1페이지" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: "2페이지" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "다음 페이지" }));
    expect(screen.getByRole("button", { name: "2페이지" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("광고 10")).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "제품명 검색" }), "홍길동");
    expect(screen.getByText("광고 10")).toBeInTheDocument();
    expect(screen.queryByText("광고 0")).not.toBeInTheDocument();
    await user.selectOptions(screen.getByRole("combobox", { name: "검토 단계" }), "CANCELED");
    expect(await screen.findByText("검토할 보고서가 없습니다.")).toBeInTheDocument();
  });

  it("applies a dashboard action filter to the marketing list API", async () => {
    const listReviews = vi.fn().mockResolvedValue({ items: [], nextCursor: null });
    renderReviews(new ApiProvider({ reviewFlow: { listReviews } as unknown as ReviewFlowApi }), "/reviews?action=RECHECK_SUGGESTION");
    await waitFor(() => expect(listReviews).toHaveBeenCalledWith(expect.objectContaining({ action: "RECHECK_SUGGESTION" })));
  });

  it("filters the AI judgment on screen and shows counts on the judgment tabs", async () => {
    const listReviews = vi.fn().mockResolvedValue({ items: [backendItem(0), backendItem(1), backendItem(10)], nextCursor: null });
    renderReviews(new ApiProvider({ reviewFlow: { listReviews } as unknown as ReviewFlowApi }), "/reviews?aiJudgment=rejected");
    expect(await screen.findByText("광고 10")).toBeInTheDocument();
    expect(screen.queryByText("광고 0")).not.toBeInTheDocument();
    expect(listReviews).toHaveBeenCalledWith(expect.not.objectContaining({ decision: expect.anything() }));
    const tabs = within(screen.getByRole("group", { name: "AI 판정" }));
    expect(tabs.getByRole("button", { name: "부적합1" })).toHaveAttribute("aria-pressed", "true");
    expect(tabs.getByRole("button", { name: "전체3" })).toBeInTheDocument();
    await userEvent.setup().click(tabs.getByRole("button", { name: "적합2" }));
    expect(await screen.findByText("광고 0")).toBeInTheDocument();
    expect(screen.queryByText("광고 10")).not.toBeInTheDocument();
  });

  it("shows the review stage, request mark and request date per row", async () => {
    const items = [
      { ...backendItem(0), legalStatus: "PENDING", submissionId: "sub-0", sentAt: "2026-11-19T10:00:00+09:00" },
      { ...backendItem(1), version: 2, decision: "UNSUITABLE", result: "UNSUITABLE" },
      { ...backendItem(2), closeType: "PUBLISHED", result: "PUBLISHED", legalStatus: "OPINION_SENT", submissionId: "sub-2", sentAt: "2026-11-18T10:00:00+09:00" },
      { ...backendItem(3), closeType: "CANCELED", result: "CANCELED" },
      { ...backendItem(4), legalStatus: "OPINION_SENT", submissionId: "sub-4", sentAt: "2026-11-17T10:00:00+09:00" },
    ];
    renderReviews(new ApiProvider({ reviewFlow: { listReviews: vi.fn().mockResolvedValue({ items, nextCursor: null }) } as unknown as ReviewFlowApi }));
    const table = await screen.findByRole("table");
    for (const label of ["2차 심의", "게시 완료", "취소됨"]) expect(within(table).getByText(label)).toBeInTheDocument();
    expect(within(table).getAllByText("법무 검토")).toHaveLength(2);
    expect(within(table).getByRole("columnheader", { name: "진행 상태" })).toBeInTheDocument();
    for (const [name, title] of [["법무 검토 중", "법무팀이 검토하고 있습니다"], ["의견 도착", "법무팀 의견이 도착했습니다"], ["게시 완료", "게시 완료했습니다"], ["취소됨", "검토를 취소했습니다"]]) {
      expect(screen.getByRole("img", { name })).toHaveAttribute("data-tip", title); // 마우스를 올리면 설명이 뜬다
    }
    expect(screen.queryByRole("img", { name: "요청 전" })).not.toBeInTheDocument();
    expect(screen.getByText("2026.11.19")).toBeInTheDocument();
  });

  it("marks each product name with a colored dot for the AI judgment", async () => {
    const items = [
      backendItem(0),
      { ...backendItem(1), decision: "UNSUITABLE", result: "UNSUITABLE" },
      { ...backendItem(2), decision: null, result: null, runStatus: "RUNNING" },
    ];
    renderReviews(new ApiProvider({ reviewFlow: { listReviews: vi.fn().mockResolvedValue({ items, nextCursor: null }) } as unknown as ReviewFlowApi }));
    const table = await screen.findByRole("table");
    const okDot = within(table).getByRole("img", { name: "AI 판정: 적합" });
    expect(okDot).toHaveAttribute("data-tip", "AI 판정: 적합"); // 마우스를 올리면 판정이 뜬다
    expect(okDot).toHaveClass("inbox-decision-dot--ok");
    expect(within(table).getByRole("img", { name: "AI 판정: 부적합" })).toHaveClass("inbox-decision-dot--bad");
    expect(within(table).getAllByRole("img", { name: /AI 판정/ })).toHaveLength(2); // 판정 전인 건은 점이 없다
  });

  it("filters the marketing inbox by review stage and author", async () => {
    const user = userEvent.setup();
    const items = [
      { ...backendItem(0), legalStatus: "IN_REVIEW", submissionId: "sub-0" },
      { ...backendItem(1), author: { userId: "m-2", name: "담당자 B" } },
      { ...backendItem(2), version: 2, decision: "UNSUITABLE", result: "UNSUITABLE" },
    ];
    renderReviews(new ApiProvider({ reviewFlow: { listReviews: vi.fn().mockResolvedValue({ items, nextCursor: null }) } as unknown as ReviewFlowApi }));
    expect(await screen.findAllByRole("link", { name: "결과 보기" })).toHaveLength(3);
    await user.selectOptions(screen.getByRole("combobox", { name: "검토 단계" }), "LEGAL");
    expect(screen.getByText("광고 0")).toBeInTheDocument();
    expect(screen.queryByText("광고 1")).not.toBeInTheDocument();
    await user.selectOptions(screen.getByRole("combobox", { name: "검토 단계" }), "");
    await user.selectOptions(screen.getByRole("combobox", { name: "작성자" }), "담당자 B");
    expect(screen.getByText("광고 1")).toBeInTheDocument();
    expect(screen.queryByText("광고 0")).not.toBeInTheDocument();
  });

  it("keeps the dashboard legal-waiting link filter", async () => {
    const items = ["PENDING", "OPINION_SENT"].map((legalStatus, index) => ({ ...backendItem(index), legalStatus, submissionId: `sub-${index}` }));
    renderReviews(new ApiProvider({ reviewFlow: { listReviews: vi.fn().mockResolvedValue({ items, nextCursor: null }) } as unknown as ReviewFlowApi }), "/reviews?legalStage=PENDING");
    expect(await screen.findByText("광고 0")).toBeInTheDocument();
    expect(screen.queryByText("광고 1")).not.toBeInTheDocument();
  });
});
