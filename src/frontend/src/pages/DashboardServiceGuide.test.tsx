import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { DataProvider } from "../types/api";
import type { DashboardSummary, DataState } from "../types/domain";
import { DashboardPage } from "./DashboardPage";

function providerWith(role: DashboardSummary["role"]): DataProvider {
  const data: DashboardSummary = { role, asOf: "2026-12-29T12:00:00+09:00", metrics: [], tasks: [], recentReports: [] };
  return { getDashboard: async (): Promise<DataState<DashboardSummary>> => ({ status: "ready", data }) } as DataProvider;
}

async function openGuide(role: DashboardSummary["role"]) {
  render(<MemoryRouter><DashboardPage provider={providerWith(role)} /></MemoryRouter>);
  await userEvent.click(await screen.findByRole("button", { name: "서비스 안내서" }));
  return screen.getByRole("dialog");
}

describe("업무 현황 서비스 안내서 (MB-40-1, LB-49-1)", () => {
  it("마케팅: 적합만 법무로 넘어간다고 안내하고 닫을 수 있다", async () => {
    const dialog = await openGuide("MARKETING");
    expect(within(dialog).getByRole("heading", { name: "마케팅팀 서비스 안내서" })).toBeInTheDocument();
    expect(within(dialog).getByText("결과는 [검토함]에 자동으로 저장됩니다. 적합이면 법무팀으로 넘어갑니다.")).toBeInTheDocument();
    expect(within(dialog).getByRole("img", { name: "부적합이면 재심의 또는 취소로" })).toBeInTheDocument();
    expect(within(dialog).queryByText(/법무 검토 필요이면/)).not.toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: "닫기" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("법무: 의견을 보내면 사례 모아보기에 모이고, 사내 규칙은 승인 후 보고서와 대조한다", async () => {
    const dialog = await openGuide("LEGAL");
    expect(within(dialog).getByRole("heading", { name: "법무팀 서비스 안내서" })).toBeInTheDocument();
    expect(within(dialog).getByRole("img", { name: "검토 의견 전송에서 사례 모아보기로" })).toBeInTheDocument();
    expect(within(dialog).getByText("의견을 보내면")).toBeInTheDocument();
    expect(within(dialog).getByText("승인한 규칙은 이후 접수되는 보고서와 대조해 표시됩니다.")).toBeInTheDocument();
    expect(within(dialog).queryByText(/학습 자료/)).not.toBeInTheDocument();
  });

  it("관리자 업무 현황에는 안내서 버튼이 없다", async () => {
    render(<MemoryRouter><DashboardPage provider={providerWith("ADMIN")} /></MemoryRouter>);
    await screen.findByText("광고 문구 검토 현황과 최근 결과를 확인합니다.");
    expect(screen.queryByRole("button", { name: "서비스 안내서" })).not.toBeInTheDocument();
  });

  it("안내서 문구에 요체와 가운데 점을 쓰지 않는다", async () => {
    const dialog = await openGuide("MARKETING");
    expect(dialog.textContent).not.toMatch(/세요[.]/);
    expect(dialog.textContent).not.toContain("·");
    await userEvent.click(within(dialog).getByRole("button", { name: "닫기" }));
    const legal = await openGuide("LEGAL");
    expect(legal.textContent).not.toMatch(/세요[.]/);
    expect(legal.textContent).not.toContain("·");
  });
});
