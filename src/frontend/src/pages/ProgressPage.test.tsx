import { act, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { FixtureCheckProvider } from "../api/checkProvider";
import { ProgressPage } from "./ProgressPage";

describe("ProgressPage", () => {
  it("renders the current step, history, and report navigation", async () => {
    render(<MemoryRouter initialEntries={["/progress/fixture-check-1"]}><Routes><Route path="/progress/:checkId" element={<ProgressPage provider={new FixtureCheckProvider()} />} /></Routes></MemoryRouter>);

    expect(await screen.findByRole("heading", { name: "진행 상황" })).toBeInTheDocument();
    expect(screen.getAllByText("RA 검토").length).toBeGreaterThan(0);
    expect(screen.getByText("자동 검사 완료")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "검토함 보기" })).toHaveAttribute("href", "/reviews");
  });

  it("renders the API run status on the progress page", async () => {
    const provider = {
      getProgress: vi.fn().mockResolvedValue({
        status: "ready",
        data: {
          id: "review-1", title: "API 검토", currentStep: "AI_SCREENING", owner: "AI", requestedAt: "2026-12-01T09:00:00+09:00",
          steps: [{ id: "AI_SCREENING", label: "AI 검토", status: "in-progress", owner: "AI", detail: "RUNNING" }], history: [], runStatus: "RUNNING", error: null,
        },
      }),
    } as never;

    render(<MemoryRouter initialEntries={["/progress/review-1"]}><Routes><Route path="/progress/:checkId" element={<ProgressPage provider={provider} />} /></Routes></MemoryRouter>);

    expect(await screen.findByRole("heading", { name: "실행 상태" })).toBeInTheDocument();
    expect(screen.getAllByText("RUNNING").length).toBeGreaterThan(0);
    expect(screen.queryByRole("heading", { name: "처리 기록" })).not.toBeInTheDocument();
  });

  it("renders backend failure details when the run fails", async () => {
    const provider = {
      getProgress: vi.fn().mockResolvedValue({
        status: "ready",
        data: {
          id: "review-1", title: "API 검토", currentStep: "AI_SCREENING", owner: "AI", requestedAt: "2026-12-01T09:00:00+09:00",
          steps: [{ id: "AI_SCREENING", label: "AI 검토", status: "skipped", owner: "AI", detail: "FAILED" }], history: [], runStatus: "FAILED", error: { code: "RUN_FAILED", message: "분석 서비스 응답 실패", retryable: true },
        },
      }),
    } as never;

    render(<MemoryRouter initialEntries={["/progress/review-1"]}><Routes><Route path="/progress/:checkId" element={<ProgressPage provider={provider} />} /></Routes></MemoryRouter>);

    expect(await screen.findByText("RUN_FAILED")).toBeInTheDocument();
    expect(screen.getByText("분석 서비스 응답 실패")).toBeInTheDocument();
  });

  it("refreshes an active API run until the failure is visible", async () => {
    const base = { id: "review-1", title: "API 검토", currentStep: "AI_SCREENING", owner: "AI", requestedAt: "2026-12-07", steps: [], history: [] };
    const getProgress = vi.fn()
      .mockResolvedValueOnce({ status: "ready", data: { ...base, runStatus: "QUEUED", error: null } })
      .mockResolvedValue({ status: "ready", data: { ...base, runStatus: "FAILED", error: { code: "RUN_TIMEOUT", message: "검토 시간이 초과되었습니다.", retryable: true } } });
    render(<MemoryRouter initialEntries={["/progress/review-1"]}><Routes><Route path="/progress/:checkId" element={<ProgressPage provider={{ getProgress } as never} />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("QUEUED")).toBeInTheDocument();
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 4200)); });
    expect(screen.getByText("RUN_TIMEOUT")).toBeInTheDocument();
    expect(getProgress).toHaveBeenCalledTimes(2);
  }, 7000);
});
