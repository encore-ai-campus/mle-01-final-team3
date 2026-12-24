import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider } from "../api/apiProvider";
import { FixtureLibraryApi } from "../api/libraryFixture";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import { parseLegalSubmissionDetail, type LegalSubmissionDetail, type RuleCheck } from "../api/reviewFlowTypes";
import { ReviewToastProvider } from "../components/ui/ReviewToast";
import { LegalReviewDetail } from "./LegalReviewDetail";
import { LegalSubmissionsPage } from "./LegalSubmissionsPage";

const LAW = "식품 등의 표시ㆍ광고에 관한 법률 제8조 제1항 제1호";
const hit = { ruleId: "rule_1", code: "R-1", rule: "일반식품에 면역 기능 표현을 쓰지 않는다", lawRefs: [LAW], hit: true, matches: [{ phrase: "면역력을높여", text: "면역력을 높여" }] };
const miss = { ruleId: "rule_2", code: "R-2", rule: "근거 없는 1위 표현을 쓰지 않는다", lawRefs: [], hit: false, matches: [] };

const detail = (ruleCheck: RuleCheck | null | undefined, values: Record<string, unknown> = {}): LegalSubmissionDetail => parseLegalSubmissionDetail({
  submissionId: "sub_1", reviewId: "revw_1", title: "새봄 요거트", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "문구", attachments: [],
  sender: null, sentAt: "2026-12-20T10:00:00+09:00", reportRunId: "run_1", stage: "AI_SCREENING", decision: "SUITABLE",
  report: { runId: "run_1", stage: "AI_SCREENING", version: 1, reviewedText: "아침마다 면역력을 높여 주는 요거트", decision: "SUITABLE", summary: "요약", improvementNote: null, findings: [], legalCheckFlags: [] },
  previousReport: null, ruleCheck, legalStatus: "IN_REVIEW", reviewer: null, startedAt: null, decidedAt: null, reason: null, allowedActions: ["SEND_OPINION"], ...values,
});

async function open(ruleCheck: RuleCheck | null | undefined, values?: Record<string, unknown>) {
  const recheckRules = vi.fn().mockResolvedValue({ status: "DONE", results: [miss] });
  const reviewFlow = { getLegalSubmission: vi.fn().mockResolvedValue(detail(ruleCheck, values)), getRunEvents: vi.fn().mockRejectedValue(new Error("없음")), recheckRules } as unknown as ReviewFlowApi;
  render(<MemoryRouter><ReviewToastProvider><LegalReviewDetail provider={new ApiProvider({ reviewFlow, library: new FixtureLibraryApi() })} submissionId="sub_1" /></ReviewToastProvider></MemoryRouter>);
  await screen.findByRole("heading", { name: "새봄 요거트" });
  return { recheckRules, user: userEvent.setup() };
}

describe("법무 보고서: 사내 규칙 확인", () => {
  it("걸린 규칙은 자세히, 안 걸린 규칙은 '해당 없음'으로 보이고 문구에 밑줄이 그어진다", async () => {
    const { user } = await open({ status: "DONE", results: [hit, miss] });
    const box = screen.getByRole("region", { name: "사내 규칙 확인" });
    // 12/24: 제목 옆 요약 설명은 없다
    expect(box).not.toHaveTextContent(/켜진 규칙|걸린 규칙 없음/);
    expect(within(box).getByRole("article", { name: "R-1 걸림" })).toHaveTextContent(LAW);
    expect(within(box).getByText("해당 없음").closest("li")).toHaveTextContent("R-2");
    expect(screen.getByText("면역력을 높여", { selector: "mark" })).toBeInTheDocument();
    expect(await within(box).findByText(/같은 규칙으로 의견 3건/)).toBeInTheDocument();
    await user.click(within(box).getByRole("button", { name: "R-1 사례 보기" }));
    const cases = await screen.findByRole("dialog", { name: "R-1 이전 사례 3건" });
    expect(cases).toHaveTextContent("단호박 스프");
  });

  it("[이 규칙으로 의견 쓰기]는 쓰던 의견 아래에 붙이고, 규칙 번호와 문장은 넣지 않는다", async () => {
    const { user } = await open({ status: "DONE", results: [hit] });
    const opinion = screen.getByRole("textbox", { name: "검토 의견" }) as HTMLTextAreaElement;
    await user.type(opinion, "먼저 쓴 의견");
    await user.click(screen.getByRole("button", { name: "이 규칙으로 의견 쓰기" }));
    expect(opinion.value).toMatch(/^먼저 쓴 의견\n\n“면역력을 높여” 표현은/);
    expect(opinion.value).toContain(LAW);
    expect(opinion.value).not.toContain("R-1"); // 마케팅과 챗봇에 전달되는 글이다
    expect(opinion.value).not.toContain(hit.rule);
    expect(opinion).toHaveFocus();
    expect(screen.getByText(/사내 규칙 R-1 내용으로 채웠습니다/)).toBeInTheDocument();
  });

  it("담당자가 아니면 의견 쓰기 버튼이 없다", async () => {
    await open({ status: "DONE", results: [hit] }, { allowedActions: [] });
    expect(screen.queryByRole("button", { name: "이 규칙으로 의견 쓰기" })).not.toBeInTheDocument();
  });

  it.each([[{ status: "FAILED", results: [] } as RuleCheck, "다시 확인"], [null, "지금 확인"]])("대조 기록이 없거나 실패하면 다시 대조한다", async (check, label) => {
    const { user, recheckRules } = await open(check);
    await user.click(screen.getByRole("button", { name: label }));
    expect(recheckRules).toHaveBeenCalledWith("sub_1");
    expect(await screen.findByText("해당 없음")).toBeInTheDocument();
  });

  it("사용 중인 규칙이 없었으면 그렇게 알린다", async () => {
    await open({ status: "DONE", results: [] });
    expect(screen.getByRole("region", { name: "사내 규칙 확인" })).toHaveTextContent("사용 중인 사내 규칙이 없습니다");
  });
  it("예전 백엔드 응답(ruleCheck 없음)이면 칸을 그리지 않는다", async () => {
    await open(undefined);
    expect(screen.queryByRole("region", { name: "사내 규칙 확인" })).not.toBeInTheDocument();
  });
});

it("법무 검토함에 걸린 규칙 번호가 보이고 걸린 건만 거를 수 있다", async () => {
  const items = [["R-1", "R-3"], [], undefined].map((ruleCodes, index) => ({
    submissionId: `sub-${index}`, reviewId: `review-${index}`, title: `보고서 ${index}`, reportRunId: `run-${index}`, stage: "AI_SCREENING", decision: "SUITABLE",
    ruleCodes, legalStatus: "PENDING", reviewer: null, sentAt: "2026-12-20T10:00:00+09:00", decidedAt: null, allowedActions: [],
  }));
  const reviewFlow = { listLegalSubmissions: vi.fn().mockResolvedValue({ items, nextCursor: null }) } as unknown as ReviewFlowApi;
  render(<MemoryRouter><LegalSubmissionsPage provider={new ApiProvider({ reviewFlow })} /></MemoryRouter>);
  expect((await screen.findByText("R-1")).closest("tr")).toHaveTextContent("보고서 0");
  await userEvent.setup().selectOptions(screen.getByRole("combobox", { name: "사내 규칙" }), "HIT");
  expect(screen.getAllByRole("link", { name: "결과 보기" })).toHaveLength(1);
});
