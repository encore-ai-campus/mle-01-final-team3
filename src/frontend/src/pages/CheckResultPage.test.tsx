import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { FixtureCheckProvider } from "../api/checkProvider";
import type { CheckDataProvider } from "../types/api";
import type { CheckResult, DataState } from "../types/domain";
import { CheckResultPage } from "./CheckResultPage";
import { ReviewToastProvider } from "../components/ui/ReviewToast";

describe("CheckResultPage", () => {
  it("links a failed model run to the report's retry action", async () => {
    const provider = new FixtureCheckProvider();
    const initial = await provider.getResult("fixture-check-1");
    if (initial.status !== "ready") throw new Error("Fixture result missing");
    vi.spyOn(provider, "getResult").mockResolvedValue({ status: "ready", data: {
      ...initial.data, reviewId: "revw_009", reportReady: false, runStatus: "FAILED",
      runError: { code: "MODEL_FAILED", message: "AI 판정 중 오류가 발생했습니다.", retryable: true },
    } });
    render(<MemoryRouter initialEntries={["/checks/fixture-check-1"]}><Routes><Route path="/checks/:checkId" element={<CheckResultPage provider={provider} />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("MODEL_FAILED")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "보고서에서 다시 검토" })).toHaveAttribute("href", "/reviews/revw_009");
  });
  it("announces a completed third review at the bottom after navigation", async () => {
    const provider = new FixtureCheckProvider();
    const result = await provider.getResult("fixture-check-1");
    if (result.status !== "ready") throw new Error("Fixture result missing");
    vi.spyOn(provider, "getResult").mockResolvedValue({ status: "ready", data: { ...result.data, reportVersion: 3, reportReady: true } });
    render(<ReviewToastProvider><MemoryRouter initialEntries={[{ pathname: "/checks/fixture-check-1", state: { reviewNoticePending: true } }]}><Routes><Route path="/checks/:checkId" element={<CheckResultPage provider={provider} />} /></Routes></MemoryRouter></ReviewToastProvider>);
    expect((await screen.findByText("3차 심의 결과가 검토함에 저장되었습니다.")).closest(".toast")).toBeInTheDocument();
    expect(screen.queryByText("3차 심의 결과가 검토함에 저장되었습니다.", { selector: ".success-banner" })).not.toBeInTheDocument();
  });
  it("waits for the backend report before announcing the saved result", async () => {
    const provider = new FixtureCheckProvider();
    const initial = await provider.getResult("fixture-check-1");
    if (initial.status !== "ready") throw new Error("Fixture result missing");
    vi.spyOn(provider, "getResult")
      .mockResolvedValueOnce({ status: "ready", data: { ...initial.data, reportReady: false, runStatus: "QUEUED" } })
      .mockResolvedValue({ status: "ready", data: { ...initial.data, reportReady: true, reportVersion: 3, runStatus: "SUCCEEDED" } });
    render(<ReviewToastProvider><MemoryRouter initialEntries={[{ pathname: "/checks/fixture-check-1", state: { reviewNoticePending: true } }]}><Routes><Route path="/checks/:checkId" element={<CheckResultPage provider={provider} />} /></Routes></MemoryRouter></ReviewToastProvider>);
    expect(await screen.findByText("QUEUED")).toBeInTheDocument();
    expect(screen.queryByText("3차 심의 결과가 검토함에 저장되었습니다.")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "상태 새로고침" }));
    expect((await screen.findByText("3차 심의 결과가 검토함에 저장되었습니다.")).closest(".toast")).toBeInTheDocument();
  });
  it("shows a queued run without a fabricated decision or report", async () => {
    const provider = new FixtureCheckProvider();
    const getResult = vi.spyOn(provider, "getResult").mockResolvedValue({ status: "ready", data: {
      id: "review-1", title: "광고", productType: "general-food", ingredient: "", channel: "SNS", copy: "문구", attachments: [], findings: [], reviewId: "review-1", nextStep: "대기", runStatus: "QUEUED", reportReady: false,
    } });
    render(<MemoryRouter initialEntries={["/checks/review-1"]}><Routes><Route path="/checks/:checkId" element={<CheckResultPage provider={provider} />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("QUEUED")).toBeInTheDocument();
    expect(screen.queryByText("적합")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "[마케팅]광고 문구 검토 보고서" })).not.toBeInTheDocument();
    expect(getResult).toHaveBeenCalledTimes(1);
  });

  it("shows the API failure reason instead of an endless loading state", async () => {
    const provider = new FixtureCheckProvider();
    vi.spyOn(provider, "getResult").mockResolvedValue({ status: "ready", data: {
      id: "review-1", title: "광고", productType: "general-food", ingredient: "", channel: "SNS", copy: "문구", attachments: [], findings: [], reviewId: "review-1", nextStep: "대기", runStatus: "FAILED", reportReady: false,
      runError: { code: "RUN_TIMEOUT", message: "검토 시간이 초과되었습니다.", retryable: true },
    } });
    render(<MemoryRouter initialEntries={["/checks/review-1"]}><Routes><Route path="/checks/:checkId" element={<CheckResultPage provider={provider} />} /></Routes></MemoryRouter>);
    expect(await screen.findByRole("alert")).toHaveTextContent("검토 시간이 초과되었습니다.");
    expect(screen.getByText("RUN_TIMEOUT")).toBeInTheDocument();
  });
  it("renders findings, evidence, alternatives, and report links", async () => {
    render(
      <MemoryRouter initialEntries={["/checks/fixture-check-1"]}>
        <Routes>
          <Route path="/checks/:checkId" element={<CheckResultPage provider={new FixtureCheckProvider()} />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "검사 결과" })).toBeInTheDocument();
    expect(screen.getByText("위반 의심")).toBeInTheDocument();
    expect(screen.getByText("적용 조항")).toBeInTheDocument();
    expect(screen.getAllByText("건강한 생활에 도움을 줄 수 있어요").length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: "검토 보고서 보기" })).toHaveAttribute("href", "/reviews/fixture-review-1");
    expect(screen.getAllByRole("heading", { name: "[마케팅]광고 문구 검토 보고서" }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("link", { name: "1차 검토 보고서" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "진행 상황 보기" })).toHaveAttribute("href", "/progress/fixture-check-1");
  });

  it("explains when a finding has no evidence or alternatives", async () => {
    const result: CheckResult = {
      id: "check-empty-evidence",
      title: "검사 결과",
      productType: "general-food",
      ingredient: "원료",
      channel: "SNS",
      copy: "문구",
      attachments: [{ id: "att-1", name: "근거자료.pdf", size: 12, type: "application/pdf", downloadUrl: "http://localhost:8000/api/v1/attachments/att-1" }],
      findings: [{ id: "finding-1", severity: "safe", phrase: "문구", reason: "안전", allowedCopy: null, evidence: [], alternatives: [] }],
      reviewId: null,
      nextStep: "확인",
    };
    const provider: CheckDataProvider = {
      downloadAttachment: async () => { throw new Error("첨부 파일을 찾을 수 없습니다."); },
      getResult: async (): Promise<DataState<CheckResult>> => ({ status: "ready", data: result }),
      saveDraft: async () => ({ status: "not-configured", message: "미설정" }),
      startCheck: async () => ({ status: "not-configured", message: "미설정" }),
      getProgress: async () => ({ status: "not-configured", message: "미설정" }),
      requestRecommendation: async () => ({ status: "not-configured", message: "미설정" }),
      requestAdCheck: async () => ({ status: "not-configured", message: "미설정" }),
      performMarketingAction: async () => ({ status: "not-configured", message: "미설정" }),
    };

    render(<MemoryRouter initialEntries={["/checks/check-empty-evidence"]}><Routes><Route path="/checks/:checkId" element={<CheckResultPage provider={provider} />} /></Routes></MemoryRouter>);

    expect(await screen.findByText("근거 자료가 없습니다.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "근거자료.pdf" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("첨부 파일을 찾을 수 없습니다.");
    expect(screen.getByText("적용할 대안 문구가 없습니다.")).toBeInTheDocument();
  });

  it("displays the recorded marketing result without judgment controls", async () => {
    render(<MemoryRouter initialEntries={["/checks/fixture-check-1"]}><Routes><Route path="/checks/:checkId" element={<CheckResultPage provider={new FixtureCheckProvider()} />} /></Routes></MemoryRouter>);

    expect((await screen.findAllByRole("heading", { name: "[마케팅]광고 문구 검토 보고서" })).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "적합" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "부적합" })).not.toBeInTheDocument();
    expect(screen.getByText("부적합", { selector: "dd" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "심의 취소" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "AI 추천 요청" })).toBeInTheDocument();
  });

});
