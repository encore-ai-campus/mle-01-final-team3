import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { FixtureCheckProvider } from "../../api/checkProvider";
import type { CheckResult } from "../../types/domain";
import { CheckReviewWorkflow } from "./CheckReviewWorkflow";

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
  it("automatically requests legal review for an approved marketing result", async () => {
    const provider = new FixtureCheckProvider();
    const performMarketingAction = vi.spyOn(provider, "performMarketingAction");

    render(<MemoryRouter initialEntries={["/checks/fixture-check-approved"]}><Routes><Route path="/checks/:checkId" element={<CheckReviewWorkflow result={approvedResult} provider={provider} />} /><Route path="/reviews" element={<h1>검토함</h1>} /></Routes></MemoryRouter>);

    expect(screen.getByRole("heading", { name: "[마케팅]광고 문구 검토 보고서", level: 2 })).toBeInTheDocument();
    expect(screen.getByText("법무팀 검토를 자동으로 요청합니다.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "법무팀 검토 요청" })).not.toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "검토함" })).toBeInTheDocument();
    expect(performMarketingAction).toHaveBeenCalledWith({ checkId: approvedResult.id, reviewId: approvedResult.reviewId, action: "request-legal-review" });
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
    expect(within(await screen.findByRole("dialog")).getByRole("button", { name: "추천 문구로 재검사" })).toBeInTheDocument();
  });

  it("requests legal review again when a different approved result is rendered", async () => {
    const provider = new FixtureCheckProvider();
    const performMarketingAction = vi.spyOn(provider, "performMarketingAction").mockResolvedValue({ status: "loading" });
    const changedResult = { ...approvedResult, id: "fixture-check-approved-2", reviewId: "fixture-review-approved-2" };
    const view = render(<MemoryRouter initialEntries={["/checks/fixture-check-approved"]}><Routes><Route path="/checks/:checkId" element={<CheckReviewWorkflow result={approvedResult} provider={provider} />} /></Routes></MemoryRouter>);

    await waitFor(() => expect(performMarketingAction).toHaveBeenCalledTimes(1));
    view.rerender(<MemoryRouter initialEntries={["/checks/fixture-check-approved-2"]}><Routes><Route path="/checks/:checkId" element={<CheckReviewWorkflow result={changedResult} provider={provider} />} /></Routes></MemoryRouter>);
    await waitFor(() => expect(performMarketingAction).toHaveBeenCalledTimes(2));
    expect(performMarketingAction).toHaveBeenLastCalledWith({ checkId: changedResult.id, reviewId: changedResult.reviewId, action: "request-legal-review" });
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
    await user.click(within(dialog).getByRole("button", { name: "추천 문구로 재검사" }));
    expect(requestAdCheck).toHaveBeenCalledWith(expect.objectContaining({ copy: "건강한 생활에 도움을 줄 수 있어요" }), "fixture-check-rejected");
    expect(await screen.findByRole("heading", { name: "재검사 결과" })).toBeInTheDocument();
  });
});
