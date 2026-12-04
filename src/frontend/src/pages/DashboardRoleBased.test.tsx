import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { DataProvider } from "../types/api";
import type { DashboardSummary, DataState } from "../types/domain";
import { DashboardPage } from "./DashboardPage";

function providerWith(data: DashboardSummary): DataProvider {
  return { getDashboard: async (): Promise<DataState<DashboardSummary>> => ({ status: "ready", data }) } as DataProvider;
}

const marketingDashboard: DashboardSummary = {
  role: "MARKETING",
  asOf: "2026-11-30T12:00:00+09:00",
  metrics: [
    { id: "completed-reviews", label: "이번 달 검토", value: 12 },
    { id: "ra-reviews", label: "이번 달 AI 추천", value: 3 },
    { id: "legal-sent-reviews", label: "이번 달 법무 요청", value: 5 },
  ],
    tasks: [{ id: "unsuitable-to-act", label: "조치가 필요한 부적합", count: 2, path: "/reviews?aiJudgment=rejected&assignee=ME&action=RUN_RA" }],
  recentReports: [{ id: "revw_001", title: "홍삼 광고", author: "마케팅 담당자", status: "marketing-completed-approved", judgment: "approved", processedAt: null, detailPath: "/reviews/revw_001" }],
};

const legalDashboard: DashboardSummary = {
  role: "LEGAL",
  asOf: "2026-11-30T12:00:00+09:00",
  metrics: [{ id: "received-this-month", label: "이번 달 접수", value: 8 }],
  tasks: [{ id: "pending", label: "검토 대기", count: 3, path: "/legal-submissions?status=PENDING" }],
  recentReports: [{ id: "sub_001", title: "홍삼 광고", author: "미지정", status: "legal-pending", judgment: "approved", processedAt: null, detailPath: "/legal-submissions/sub_001" }],
};

describe("role-based dashboard", () => {
  it("renders marketing metrics, aggregate task links, and review detail links without legacy advertiser text", async () => {
    render(<MemoryRouter><DashboardPage provider={providerWith(marketingDashboard)} /></MemoryRouter>);

    expect(await screen.findByText("이번 달 검토")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /조치가 필요한 부적합/ })).toHaveAttribute("href", "/reviews?aiJudgment=rejected&assignee=ME&action=RUN_RA");
    expect(screen.getByRole("link", { name: "홍삼 광고" })).toHaveAttribute("href", "/reviews/revw_001");
    expect(screen.queryByText("광고주")).not.toBeInTheDocument();
    expect(screen.queryByText("sendToLegal")).not.toBeInTheDocument();
  });

  it("renders legal metrics, legal task links, and legal submission detail links", async () => {
    render(<MemoryRouter><DashboardPage provider={providerWith(legalDashboard)} /></MemoryRouter>);

    expect(await screen.findByText("8")).toBeInTheDocument();
    expect(screen.getByText("이번 달 접수")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /검토 대기/ })).toHaveAttribute("href", "/legal-submissions?status=PENDING");
    expect(screen.getByRole("link", { name: "홍삼 광고" })).toHaveAttribute("href", "/legal-submissions/sub_001");
  });
});
