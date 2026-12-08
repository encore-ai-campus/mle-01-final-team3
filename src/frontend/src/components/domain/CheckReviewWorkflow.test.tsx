import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { FixtureCheckProvider } from "../../api/checkProvider";
import type { CheckResult } from "../../types/domain";
import { CheckReviewWorkflow } from "./CheckReviewWorkflow";
import { ReviewToastProvider } from "../ui/ReviewToast";

const approvedResult: CheckResult = {
  id: "fixture-check-approved",
  title: "적합 광고",
  productType: "general-food",
  ingredient: "원료",
  channel: "상세페이지",
  copy: "안전한 광고 문구입니다.",
  attachments: [],
  findings: [],
  reviewId: "fixture-review-approved",
  nextStep: "법무팀 검토를 요청합니다.",
  marketingJudgment: "approved",
};

const rejectedResult: CheckResult = {
  ...approvedResult,
  id: "fixture-check-rejected",
  title: "부적합 광고",
  reviewId: "fixture-review-rejected",
  marketingJudgment: "rejected",
  findings: [{ id: "finding-1", severity: "violation-suspected", phrase: "효과를 보장합니다", reason: "확인 필요", allowedCopy: "도움을 줄 수 있어요", evidence: [], alternatives: ["도움을 줄 수 있어요"] }],
  recommendations: ["도움을 줄 수 있어요"],
};

describe("CheckReviewWorkflow", () => {
  it("requires confirmation before canceling the check result", async () => {
    const user = userEvent.setup();
    const provider = new FixtureCheckProvider();
    const performMarketingAction = vi.spyOn(provider, "performMarketingAction");
    render(<ReviewToastProvider><MemoryRouter initialEntries={["/checks/fixture-check-rejected"]}><Routes><Route path="/checks/:checkId" element={<CheckReviewWorkflow result={rejectedResult} provider={provider} />} /><Route path="/reviews" element={<h1>검토함</h1>} /></Routes></MemoryRouter></ReviewToastProvider>);
    await user.click(screen.getByRole("button", { name: "심의 취소" }));
    expect(performMarketingAction).not.toHaveBeenCalled();
    await user.click(within(screen.getByRole("dialog", { name: "심의를 취소하시겠습니까?" })).getByRole("button", { name: "심의 취소" }));
    expect(performMarketingAction).toHaveBeenCalledWith(expect.objectContaining({ action: "cancel-review" }));
    expect(await screen.findByRole("heading", { name: "검토함" })).toBeInTheDocument();
    expect(screen.getByText("심의를 취소했습니다.").closest(".toast")).toBeInTheDocument();
  });

  it("keeps a different author's result read only", () => {
    const provider = new FixtureCheckProvider();
    render(<MemoryRouter><CheckReviewWorkflow result={{ ...rejectedResult, allowedActions: [], runStatus: "SUCCEEDED", authorName: "담당자 C" }} provider={provider} /></MemoryRouter>);
    expect(screen.getByRole("button", { name: "심의 취소" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "AI 추천 요청" })).toBeDisabled();
    expect(screen.getByText("작성자(담당자 C)만 할 수 있습니다.")).toBeInTheDocument();
  });

  it("reopens an existing backend suggestion after a page reload", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><CheckReviewWorkflow result={{ ...rejectedResult, allowedActions: ["RECHECK_SUGGESTION", "DISMISS_SUGGESTION"], recommendations: ["수정된 광고 문구"] }} provider={new FixtureCheckProvider()} /></MemoryRouter>);
    await user.click(screen.getByRole("button", { name: "AI 추천 문구 보기" }));
    expect(screen.getByRole("dialog", { name: "AI 추천 문구" })).toHaveTextContent("수정된 광고 문구");
    expect(screen.getByRole("button", { name: "재심의" })).toBeEnabled();
  });
  it("shows automatic legal handoff without sending another request", () => {
    const provider = new FixtureCheckProvider();
    const performMarketingAction = vi.spyOn(provider, "performMarketingAction");

    render(<MemoryRouter initialEntries={["/checks/fixture-check-approved"]}><Routes><Route path="/checks/:checkId" element={<CheckReviewWorkflow result={approvedResult} provider={provider} />} /><Route path="/reviews" element={<h1>검토함</h1>} /></Routes></MemoryRouter>);

    expect(screen.getByRole("heading", { name: "[마케팅]광고 문구 검토 보고서", level: 2 })).toBeInTheDocument();
    expect(screen.getByText("법무팀 검토를 자동으로 요청합니다.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "법무팀 검토 요청" })).not.toBeInTheDocument();
    expect(screen.getByText("적합 보고서가 법무팀 검토함에 자동 접수되었습니다.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "검토함" })).not.toBeInTheDocument();
    expect(performMarketingAction).not.toHaveBeenCalled();
  });

  it("shows the generated recommendation before the user decides whether to recheck", async () => {
    const user = userEvent.setup();
    const provider = new FixtureCheckProvider();

    render(<MemoryRouter initialEntries={["/checks/fixture-check-rejected"]}><Routes><Route path="/checks/:checkId" element={<CheckReviewWorkflow result={rejectedResult} provider={provider} />} /><Route path="/reviews" element={<h1>검토함</h1>} /></Routes></MemoryRouter>);

    expect(screen.queryByText("도움을 줄 수 있어요")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "심의 취소" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "AI 추천 요청" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(within(await screen.findByRole("dialog")).getByText("추천 광고 문구")).toBeInTheDocument();
    expect(within(await screen.findByRole("dialog")).getByText("건강한 생활에 도움을 줄 수 있어요")).toBeInTheDocument();
    expect(within(await screen.findByRole("dialog")).getByRole("button", { name: "재심의" })).toBeInTheDocument();
  });

  it("does not request legal review when a different approved result is rendered", () => {
    const provider = new FixtureCheckProvider();
    const performMarketingAction = vi.spyOn(provider, "performMarketingAction").mockResolvedValue({ status: "loading" });
    const changedResult = { ...approvedResult, id: "fixture-check-approved-2", reviewId: "fixture-review-approved-2" };
    const view = render(<MemoryRouter initialEntries={["/checks/fixture-check-approved"]}><Routes><Route path="/checks/:checkId" element={<CheckReviewWorkflow result={approvedResult} provider={provider} />} /></Routes></MemoryRouter>);

    expect(performMarketingAction).not.toHaveBeenCalled();
    view.rerender(<MemoryRouter initialEntries={["/checks/fixture-check-approved-2"]}><Routes><Route path="/checks/:checkId" element={<CheckReviewWorkflow result={changedResult} provider={provider} />} /></Routes></MemoryRouter>);
    expect(performMarketingAction).not.toHaveBeenCalled();
  });

  it("keeps the result screen when the user closes the recommendation without rechecking", async () => {
    const user = userEvent.setup();
    const provider = new FixtureCheckProvider();

    render(<MemoryRouter initialEntries={["/checks/fixture-check-rejected"]}><Routes><Route path="/checks/:checkId" element={<CheckReviewWorkflow result={rejectedResult} provider={provider} />} /><Route path="/reviews" element={<h1>검토함</h1>} /></Routes></MemoryRouter>);

    await user.click(screen.getByRole("button", { name: "AI 추천 요청" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getAllByRole("button", { name: "닫기" }).at(-1)!);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "[마케팅]광고 문구 검토 보고서", level: 2 })).toBeInTheDocument();
  });

  it("runs the next ad check only after the user confirms the recommendation", async () => {
    const user = userEvent.setup();
    const provider = new FixtureCheckProvider();
    const requestAdCheck = vi.spyOn(provider, "requestAdCheck");

    render(<MemoryRouter initialEntries={["/checks/fixture-check-rejected"]}><Routes><Route path="/checks/:checkId" element={<CheckReviewWorkflow result={rejectedResult} provider={provider} />} /><Route path="/checks/fixture-check-recheck-1" element={<h1>재검사 결과</h1>} /></Routes></MemoryRouter>);

    await user.click(screen.getByRole("button", { name: "AI 추천 요청" }));
    const dialog = await screen.findByRole("dialog");
    expect(requestAdCheck).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "재심의" }));
    expect(requestAdCheck).toHaveBeenCalledWith(expect.objectContaining({ copy: "건강한 생활에 도움을 줄 수 있어요" }), "fixture-check-rejected");
    expect(await screen.findByRole("heading", { name: "재검사 결과" })).toBeInTheDocument();
  });
});
