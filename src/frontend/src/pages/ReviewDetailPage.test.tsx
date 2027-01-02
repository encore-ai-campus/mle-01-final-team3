import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FixtureProvider } from "../api/fixtureProvider";
import { ApiProvider } from "../api/apiProvider";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import { ReviewDetailPage } from "./ReviewDetailPage";
import { AuthContext, type AuthContextValue } from "../auth/context";
import { ReviewToastProvider } from "../components/ui/ReviewToast";

describe("ReviewDetailPage", () => {
  const unsuitableDetail = {
    reviewId: "revw_marketing", title: "광고 보고서", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "광고 문구",
    author: { userId: "author_1", name: "담당자 C" }, createdAt: "2026-12-08T10:00:00+09:00", runStatus: "SUCCEEDED", latestRunId: "run_1",
    report: { runId: "run_1", stage: "AI_SCREENING", version: 1, reviewedText: "광고 문구", decision: "UNSUITABLE", summary: "근거 부족", improvementNote: null, findings: [] },
    previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: ["RUN_RA", "CANCEL"],
  };
  const renderMarketing = (reviewFlow: ReviewFlowApi) => render(<ReviewToastProvider><MemoryRouter initialEntries={["/reviews/revw_marketing"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={new ApiProvider({ reviewFlow })} workflowRole="marketing" />} /><Route path="/reviews" element={<p>검토함 도착</p>} /><Route path="/checks/:checkId" element={<p>추론 경로 도착</p>} /></Routes></MemoryRouter></ReviewToastProvider>);

  it("requires the intended copy and sends what the marketer enters", async () => {
    const user = userEvent.setup();
    const closeReview = vi.fn().mockRejectedValueOnce({ kind: "http", message: "게시 문구가 승인본과 다릅니다." }).mockResolvedValue({ closeType: "PUBLISHED" });
    const approved = { ...unsuitableDetail.report, decision: "SUITABLE", reviewedText: "승인된 초안" };
    renderMarketing({ getReview: vi.fn().mockResolvedValue({ ...unsuitableDetail, report: approved, allowedActions: ["PUBLISH"] }), closeReview } as unknown as ReviewFlowApi);
    await user.click(await screen.findByRole("button", { name: "게시 완료" }));
    const dialog = screen.getByRole("dialog", { name: "게시 문구 확인" });
    const confirm = within(dialog).getByRole("button", { name: "문구 확인 및 게시 완료" });
    expect(confirm).toBeDisabled();
    expect(closeReview).not.toHaveBeenCalled();
    await user.type(within(dialog).getByRole("textbox", { name: "실제 게시 문구" }), "게시할 문구");
    await user.click(confirm);
    expect(closeReview).toHaveBeenCalledWith("revw_marketing", "PUBLISHED", undefined, "게시할 문구");
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("게시 문구가 승인본과 다릅니다.");
    const field = within(dialog).getByRole("textbox", { name: "실제 게시 문구" });
    expect(field).toHaveValue("게시할 문구");
    await user.clear(field);
    await user.type(field, "승인된 초안");
    await user.click(confirm);
    expect(await screen.findByText("검토함 도착")).toBeInTheDocument();
  });

  it("shows the immediately preceding report under the latest third review", async () => {
    const previous = { runId: "run_2", stage: "RA_RECHECK", version: 2, reviewedText: "2차 문구", decision: "UNSUITABLE", summary: "2차 판정 근거", improvementNote: "표현 수정", findings: [] };
    const current = { ...unsuitableDetail.report, runId: "run_3", stage: "RA_RECHECK", version: 3, reviewedText: "3차 문구", summary: "3차 판정 근거" };
    renderMarketing({ getReview: vi.fn().mockResolvedValue({ ...unsuitableDetail, report: current, previousReport: previous }) } as unknown as ReviewFlowApi);
    expect((await screen.findAllByText("3차 문구")).length).toBeGreaterThan(0);
    const sheet = screen.getByRole("article", { name: "AI 심의 보고서" });
    const prior = screen.getByRole("region", { name: "이전 문구와 법무 의견" });
    expect(sheet).toHaveTextContent("v3");
    expect(sheet).toHaveTextContent("3차 심의(추천 문구)");
    expect(screen.getByRole("heading", { name: "이전 문구 v2 (2차 부적합)" })).toBeInTheDocument();
    expect(prior).toHaveTextContent("2차 문구");
    expect(prior).not.toHaveTextContent("3차 문구");
    expect(screen.getByText("3차 문구").compareDocumentPosition(prior) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("distinguishes the second review from its first review", async () => {
    const current = { ...unsuitableDetail.report, runId: "run_2", stage: "RA_RECHECK", version: 2, reviewedText: "2차 문구" };
    const previous = { ...unsuitableDetail.report, reviewedText: "1차 문구" };
    renderMarketing({ getReview: vi.fn().mockResolvedValue({ ...unsuitableDetail, report: current, previousReport: previous }) } as unknown as ReviewFlowApi);
    const prior = await screen.findByRole("region", { name: "이전 문구와 법무 의견" });
    expect(screen.getByRole("article", { name: "AI 심의 보고서" })).toHaveTextContent("2차 문구");
    expect(screen.getByRole("heading", { name: "이전 문구 v1 (1차 부적합)" })).toBeInTheDocument();
    expect(prior).toHaveTextContent("1차 문구");
    expect(prior).not.toHaveTextContent("2차 문구");
  });

  it.each([[[{ rule: "CODE_NOT_IN_CITED_LAW", message: "해당하지 않는 조항이 인용되었습니다." }], 1], [[], 0]])("shows the legal check mark next to the review round (%#)", async (legalCheckFlags, count) => {
    renderMarketing({ getReview: vi.fn().mockResolvedValue({ ...unsuitableDetail, report: { ...unsuitableDetail.report, legalCheckFlags } }) } as unknown as ReviewFlowApi);
    expect((await screen.findByText("1차 심의")).parentElement).toHaveTextContent(count ? "1차 심의법무 검토 필요" : "1차 심의");
    expect(screen.queryAllByText("법무 검토 필요")).toHaveLength(count);
  });

  it("does not show a previous report for the first review", async () => {
    renderMarketing({ getReview: vi.fn().mockResolvedValue(unsuitableDetail) } as unknown as ReviewFlowApi);
    expect(await screen.findByRole("heading", { name: "검토한 광고 문구" })).toBeInTheDocument();
    expect(screen.queryByText("근거 부족")).not.toBeInTheDocument(); // 12/31: 검토 요약(판단 근거와 같은 글) 칸은 뺀다
    expect(screen.queryByRole("region", { name: "이전 문구와 법무 의견" })).not.toBeInTheDocument();
  });

  it("hides the legal opinion block until legal sends an opinion", async () => {
    const legal = { submissionId: "legal_1", legalStatus: "PENDING", reviewer: null, sentAt: "2026-12-09T09:00:00+09:00", decidedAt: null, reason: null };
    renderMarketing({ getReview: vi.fn().mockResolvedValue({ ...unsuitableDetail, legal }) } as unknown as ReviewFlowApi);
    expect(await screen.findByRole("heading", { name: "검토한 광고 문구" })).toBeInTheDocument();
    expect(screen.queryByText("근거 부족")).not.toBeInTheDocument(); // 12/31: 검토 요약(판단 근거와 같은 글) 칸은 뺀다
    expect(screen.queryByText("법무팀 검토 의견")).not.toBeInTheDocument();
    expect(screen.queryByText("검토 대기")).not.toBeInTheDocument();
  });

  it("shows a sent legal opinion on the marketing report", async () => {
    const legal = { submissionId: "legal_1", legalStatus: "OPINION_SENT", reviewer: { userId: "law_1", name: "법무" }, sentAt: "2026-12-09T09:00:00+09:00", decidedAt: "2026-12-09T10:00:00+09:00", reason: "표현 근거를 보완해 주세요." };
    renderMarketing({ getReview: vi.fn().mockResolvedValue({ ...unsuitableDetail, legal }) } as unknown as ReviewFlowApi);
    expect(await screen.findByText("법무팀 검토 의견")).toBeInTheDocument();
    expect(screen.getByText("의견 도착")).toBeInTheDocument();
    expect(screen.getByText("표현 근거를 보완해 주세요.")).toBeInTheDocument();
  });

  it("confirms cancellation and moves to the inbox only after the API succeeds", async () => {
    const user = userEvent.setup();
    let finish!: (value: unknown) => void;
    const closeReview = vi.fn().mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    renderMarketing({ getReview: vi.fn().mockResolvedValue(unsuitableDetail), closeReview } as unknown as ReviewFlowApi);
    await user.click(await screen.findByRole("button", { name: "심의 취소" }));
    expect(screen.getByRole("dialog", { name: "심의를 취소하시겠습니까?" })).toBeInTheDocument();
    expect(closeReview).not.toHaveBeenCalled();
    await user.click(screen.getByRole("dialog", { name: "심의를 취소하시겠습니까?" }).querySelector(".button--danger")!);
    expect(closeReview).toHaveBeenCalledWith("revw_marketing", "CANCELED");
    expect(screen.getByRole("button", { name: "심의 취소 중..." })).toBeDisabled();
    expect(screen.queryByText("심의를 취소했습니다.")).not.toBeInTheDocument();
    finish({ reviewId: "revw_marketing", closeType: "CANCELED", closedAt: "2026-12-08T10:01:00+09:00" });
    expect(await screen.findByText("검토함 도착")).toBeInTheDocument();
    expect(screen.getByText("심의를 취소했습니다.").closest(".toast")).toBeInTheDocument();
  });

  it("disables both marketing actions for another author", async () => {
    renderMarketing({ getReview: vi.fn().mockResolvedValue({ ...unsuitableDetail, allowedActions: [] }) } as unknown as ReviewFlowApi);
    expect(await screen.findByText(/다른 담당자가 작성한 보고서입니다/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "심의 취소" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "AI 추천 요청" })).toBeDisabled();
    expect(screen.getByText("작성자(담당자 C)만 할 수 있습니다.")).toBeInTheDocument();
  });

  it("tells another author why the buttons are locked even when an old suggestion exists", async () => {
    const auth = { isAuthenticated: true, isLoading: false, isLoggingIn: false, department: null, login: vi.fn(), logout: vi.fn(),
      user: { userId: "me_1", name: "나", email: "me@example.com", department: "MARKETING", role: "MARKETING", needsPasswordChange: false } } as unknown as AuthContextValue;
    const reviewFlow = { getReview: vi.fn().mockResolvedValue({ ...unsuitableDetail, allowedActions: [], suggestionHistory: [suggestedEntry] }) } as unknown as ReviewFlowApi;
    render(<AuthContext.Provider value={auth}><ReviewToastProvider><MemoryRouter initialEntries={["/reviews/revw_marketing"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={new ApiProvider({ reviewFlow })} workflowRole="marketing" />} /></Routes></MemoryRouter></ReviewToastProvider></AuthContext.Provider>);
    expect(await screen.findByText(/다른 담당자가 작성한 보고서입니다/)).toBeInTheDocument();
    expect(screen.queryByText("추천 문구를 확인한 뒤 재심의할 수 있습니다.")).not.toBeInTheDocument();
  });

  it("shows a canceled report with its footer note and no action buttons", async () => {
    renderMarketing({ getReview: vi.fn().mockResolvedValue({ ...unsuitableDetail, closeType: "CANCELED", closedAt: "2026-12-08T10:01:00+09:00", allowedActions: [] }) } as unknown as ReviewFlowApi);
    expect(await screen.findByText(/취소한 심의입니다/)).toBeInTheDocument();
    // 12/24: 구분점 없이 배지는 "취소됨"만, 시각은 정보 줄 "취소일"에
    expect(screen.getByText("취소됨")).toBeInTheDocument();
    expect(screen.getByText("취소일").nextElementSibling).toHaveTextContent("2026.12.08");
    expect(screen.queryByRole("button", { name: "심의 취소" })).not.toBeInTheDocument();
  });

  const suggestedEntry = {
    runId: "run_ra", runStatus: "SUCCEEDED", emphasisPoints: ["원재료"], baseCopy: null, reply: null, canRecheck: true, error: null, createdAt: "2026-12-08T10:01:00+09:00",
    suggestion: { outcome: "SUGGESTED", reason: "효능 표현을 뺐습니다.", items: [{ text: "수정된 광고 문구", reason: "근거 반영" }], excluded: [], neededInfo: [] },
  };

  it("shows a failed recommendation inside the chat and keeps the button", async () => {
    const user = userEvent.setup();
    const requestSuggestion = vi.fn().mockRejectedValue(new Error("Agent 연결 실패"));
    renderMarketing({ getReview: vi.fn().mockResolvedValue(unsuitableDetail), requestSuggestion } as unknown as ReviewFlowApi);
    await user.click(await screen.findByRole("button", { name: "AI 추천 요청" }));
    await user.click(within(screen.getByRole("dialog", { name: "AI 추천 문구" })).getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Agent 연결 실패");
    await user.click(screen.getByRole("button", { name: "창 닫기" }));
    expect(screen.getByRole("button", { name: "AI 추천 요청" })).toBeEnabled();
  });

  it("asks for suggestions in the chat and rechecks the chosen copy", async () => {
    const user = userEvent.setup();
    const getReview = vi.fn().mockResolvedValueOnce(unsuitableDetail).mockResolvedValue({ ...unsuitableDetail, suggestionHistory: [suggestedEntry], allowedActions: ["RUN_RA", "RECHECK_SUGGESTION", "DISMISS_SUGGESTION"] });
    const requestSuggestion = vi.fn().mockResolvedValue({ reviewId: "revw_marketing", runId: "run_ra", stage: "RA_SUGGEST", runStatus: "QUEUED", location: null });
    const recheckSuggestion = vi.fn().mockResolvedValue({ runId: "run_recheck" });
    const getRun = vi.fn().mockResolvedValue({ runId: "run_ra", runStatus: "SUCCEEDED" });
    renderMarketing({ getReview, requestSuggestion, recheckSuggestion, getRun } as unknown as ReviewFlowApi);
    await user.click(await screen.findByRole("button", { name: "AI 추천 요청" }));
    await user.click(screen.getByRole("button", { name: "원재료" }));
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    expect(requestSuggestion).toHaveBeenCalledWith("revw_marketing", { emphasisPoints: ["원재료"], baseCopy: null, additionalProductInfo: {}, skippedInfo: ["MAIN_INGREDIENT", "APPROVED_FUNCTION", "PRODUCT_FEATURE", "INTAKE_METHOD", "ORIGIN_MANUFACTURING"] }); // 입력 칸이 없어 없는 정보는 늘 뺀 정보로 보낸다
    await user.click(await screen.findByRole("button", { name: /^수정된 광고 문구/ }));
    await user.click(screen.getByRole("button", { name: "이 문구로 재심의" }));
    await user.click(within(screen.getByRole("dialog", { name: "이 문구로 재심의하시겠습니까?" })).getByRole("button", { name: "재심의" }));
    expect(recheckSuggestion).toHaveBeenCalledWith("revw_marketing", "run_ra", undefined, "수정된 광고 문구");
    expect(await screen.findByText("추론 경로 도착")).toBeInTheDocument();
  });

  it("restores earlier suggestions after a reload", async () => {
    const user = userEvent.setup();
    renderMarketing({ getReview: vi.fn().mockResolvedValue({ ...unsuitableDetail, suggestionHistory: [suggestedEntry], allowedActions: ["RUN_RA", "RECHECK_SUGGESTION", "DISMISS_SUGGESTION"] }) } as unknown as ReviewFlowApi);
    await user.click(await screen.findByRole("button", { name: "AI 추천 문구 보기" }));
    const dialog = screen.getByRole("dialog", { name: "AI 추천 문구" });
    expect(dialog).toHaveTextContent("원재료를 강조해줘");
    expect(within(dialog).getByRole("button", { name: /^수정된 광고 문구/ })).toBeEnabled();
  });
  afterEach(() => vi.unstubAllEnvs());
  it("renders report detail and read-only state", async () => {
    render(<MemoryRouter initialEntries={["/reviews/fixture-review-1"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={new FixtureProvider("LG-17")} />} /></Routes></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "AI 심의 보고서" })).toBeInTheDocument();
    expect(screen.getByText("다른 담당자가 처리했거나 처리 권한이 없습니다.")).toBeInTheDocument();
  });

  it("renders the backend report version and structured action state", async () => {
    vi.stubEnv("VITE_API_BASE_URL", "http://localhost:8000/api/v1");
    const downloadAttachment = vi.fn().mockRejectedValue(new Error("첨부 파일을 조회할 권한이 없습니다."));
    const reviewFlow = {
      downloadAttachment,
      getReview: async () => ({
        reviewId: "revw_001", title: "홍삼 광고", productCategory: "HEALTH_FUNCTIONAL_FOOD", recognitionNo: "2023-40", netWeight: "400g", shelfLife: "제조일로부터 6개월", channel: "DETAIL_PAGE", mainIngredients: ["홍삼"], text: "광고 문구",
        author: { userId: "usr_001", name: "마케팅 담당자" }, createdAt: "2026-11-30T10:12:03+09:00", runStatus: "SUCCEEDED", latestRunId: "run_001",
        attachments: [{ attachmentId: "att_001", filename: "근거자료.pdf", size: 123 }],
        report: { runId: "run_001", stage: "AI_SCREENING", version: 3, reviewedText: "광고 문구", decision: "SUITABLE", summary: "적합", improvementNote: null, findings: [{ sentenceId: "s1", text: "광고 문구", decision: "SUITABLE", rationale: "문제 없음", violationCode: null, sources: [], referenceCases: [], alternativeText: null }] },
        previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: [],
      }),
    } as unknown as ReviewFlowApi;

    render(<MemoryRouter initialEntries={["/reviews/revw_001"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={new ApiProvider({ reviewFlow })} />} /></Routes></MemoryRouter>);

    expect(await screen.findByText("v3")).toBeInTheDocument();
    expect(screen.getByText(/2023-40/)).toBeInTheDocument();
    expect(screen.getByText("400g")).toBeInTheDocument();
    expect(screen.getByText("제조일로부터 6개월")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "근거자료.pdf" }));
    expect(downloadAttachment).toHaveBeenCalledWith("att_001");
    expect(await screen.findByRole("alert")).toHaveTextContent("첨부 파일을 조회할 권한이 없습니다.");
    expect(screen.queryByRole("button", { name: "법무팀 검토 요청" })).not.toBeInTheDocument();
  });

  it("polls a recommendation run after the backend accepts the action", async () => {
    const user = userEvent.setup();
    const detail = {
      reviewId: "revw_002", title: "부적합 광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "기능성 문구",
      author: { userId: "usr_001", name: "마케팅 담당자" }, createdAt: "2026-11-30T10:12:03+09:00", runStatus: "SUCCEEDED", latestRunId: "run_001",
      report: { runId: "run_001", stage: "AI_SCREENING", version: 1, reviewedText: "기능성 문구", decision: "UNSUITABLE", summary: "부적합", improvementNote: null, findings: [{ sentenceId: "s1", text: "기능성 문구", decision: "UNSUITABLE", rationale: "근거", violationCode: "3", sources: [{ title: "법령", reference: "제8조", url: null, lawText: null, noticeNo: null, effectiveDate: null }], referenceCases: [], alternativeText: null }] },
      previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: ["RUN_RA"],
    };
    const getRun = vi.fn().mockResolvedValue({ reviewId: "revw_002", runId: "run_ra", stage: "RA_SUGGEST", runStatus: "SUCCEEDED", attempt: 1, updatedAt: "2026-11-30T10:12:04+09:00", startedAt: "2026-11-30T10:12:03+09:00", finishedAt: "2026-11-30T10:12:04+09:00", error: null });
    const requestRecommendation = vi.fn().mockResolvedValue({ reviewId: "revw_002", runId: "run_ra", stage: "RA_SUGGEST", runStatus: "QUEUED", location: null });
    const reviewFlow = { getReview: vi.fn().mockResolvedValue(detail), requestRecommendation, getRun } as unknown as ReviewFlowApi;

    render(<MemoryRouter initialEntries={["/reviews/revw_002"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={new ApiProvider({ reviewFlow })} />} /></Routes></MemoryRouter>);
    await user.click(await screen.findByRole("button", { name: "AI 추천 요청" }));

    expect(requestRecommendation).toHaveBeenCalledWith("revw_002");
    expect(getRun).toHaveBeenCalledWith("run_ra");
  });

  it("refreshes allowed actions when a pending run fails", async () => {
    const base = {
      reviewId: "revw_003", title: "대기 광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "광고 문구",
      author: { userId: "usr_001", name: "담당자" }, createdAt: "2026-12-07T10:00:00+09:00", latestRunId: "run_003",
      report: null, previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null,
    };
    const getReview = vi.fn()
      .mockResolvedValueOnce({ ...base, runStatus: "RUNNING", allowedActions: [] })
      .mockResolvedValue({ ...base, runStatus: "FAILED", allowedActions: ["RETRY_RUN"] });
    const getRun = vi.fn().mockResolvedValue({ reviewId: "revw_003", runId: "run_003", stage: "AI_SCREENING", runStatus: "FAILED", error: { code: "RUN_TIMEOUT", message: "검토 시간이 초과되었습니다.", retryable: true } });
    const provider = new ApiProvider({ reviewFlow: { getReview, getRun } as unknown as ReviewFlowApi });
    render(<ReviewToastProvider><MemoryRouter initialEntries={["/reviews/revw_003"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={provider} workflowRole="marketing" />} /></Routes></MemoryRouter></ReviewToastProvider>);
    expect(await screen.findByRole("alert")).toHaveTextContent("검토 시간이 초과되었습니다.");
    expect(await screen.findByRole("button", { name: "다시 검토" })).toBeInTheDocument();
  });

  it("moves to the live trace page after a retry is accepted", async () => {
    const user = userEvent.setup();
    const detail = {
      reviewId: "revw_004", title: "실패 광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "광고 문구",
      author: { userId: "usr_001", name: "담당자" }, createdAt: "2026-12-07T10:00:00+09:00", latestRunId: "run_004", runStatus: "FAILED",
      report: null, previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: ["RETRY_RUN"],
    };
    const retryRun = vi.fn().mockResolvedValue({ runId: "run_005" });
    const getRun = vi.fn().mockResolvedValue({ reviewId: "revw_004", runId: "run_004", runStatus: "FAILED", error: { code: "MODEL_FAILED", message: "AI 심의에 실패했습니다.", retryable: true } });
    const provider = new ApiProvider({ reviewFlow: { getReview: vi.fn().mockResolvedValue(detail), getRun, retryRun } as unknown as ReviewFlowApi });
    render(<ReviewToastProvider><MemoryRouter initialEntries={["/reviews/revw_004"]}><Routes><Route path="/reviews/:reviewId" element={<ReviewDetailPage provider={provider} workflowRole="marketing" />} /><Route path="/checks/:checkId" element={<p>추론 경로 도착</p>} /></Routes></MemoryRouter></ReviewToastProvider>);
    await user.click(await screen.findByRole("button", { name: "다시 검토" }));
    expect(retryRun).toHaveBeenCalledWith("run_004");
    expect(await screen.findByText("추론 경로 도착")).toBeInTheDocument();
  });
});
