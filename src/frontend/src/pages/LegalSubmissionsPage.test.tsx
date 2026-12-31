import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiProvider } from "../api/apiProvider";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import type { DataProvider } from "../types/api";
import { LegalSubmissionsPage } from "./LegalSubmissionsPage";
import { ReviewToastProvider } from "../components/ui/ReviewToast";

describe("LegalSubmissionsPage", () => {
  afterEach(() => vi.unstubAllEnvs());
  it("uses the same inbox table for fixture legal reviews", async () => {
    const provider = { listReviews: vi.fn().mockResolvedValue({ status: "ready", data: [{
      id: "fixture-review-1", title: "홍삼 광고", status: "legal-pending", judgment: "approved", assignee: null,
      sentAt: "2026-12-04T10:00:00+09:00", processedAt: null,
    }] }) } as unknown as DataProvider;
    render(<MemoryRouter><LegalSubmissionsPage provider={provider} /></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "검토함" })).toBeInTheDocument();
    expect(await screen.findByRole("columnheader", { name: "보고서" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "AI 판정" })).not.toBeInTheDocument(); // 법무로는 적합만 넘어와서 칸이 없다
    expect(screen.getByRole("link", { name: "결과 보기" })).toHaveAttribute("href", "/reviews/fixture-review-1");
  });
  it("keeps the submission list area when the API request fails", async () => {
    const reviewFlow = { listLegalSubmissions: vi.fn().mockRejectedValue(new TypeError("Failed to fetch")) } as unknown as ReviewFlowApi;
    render(<MemoryRouter><LegalSubmissionsPage provider={new ApiProvider({ reviewFlow })} /></MemoryRouter>);

    expect(await screen.findByText("데이터를 불러오지 못했습니다.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "보고서 목록" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  });

  it("shows the check icon only on rows that need a legal check", async () => {
    const items = [true, false, undefined].map((needsLegalCheck, index) => ({
      submissionId: `sub-${index}`, reviewId: `review-${index}`, title: `보고서 ${index}`,
      reportRunId: `run-${index}`, stage: "AI_SCREENING", decision: "SUITABLE", needsLegalCheck,
      legalStatus: "PENDING", reviewer: null, sentAt: "2026-12-17T10:00:00+09:00", decidedAt: null, allowedActions: [],
    }));
    const reviewFlow = { listLegalSubmissions: vi.fn().mockResolvedValue({ items, nextCursor: null }) } as unknown as ReviewFlowApi;
    render(<MemoryRouter><LegalSubmissionsPage provider={new ApiProvider({ reviewFlow })} /></MemoryRouter>);
    const icon = await screen.findByRole("img", { name: "법무 검토 필요" });
    expect(icon.closest("tr")).toHaveTextContent("보고서 0");
    expect(screen.getByText(/확인이 필요한 건입니다/)).toBeInTheDocument();
  });

  it("shows company rule hits as badges next to the title instead of a column", async () => {
    const items = [["R-2"], []].map((ruleCodes, index) => ({
      submissionId: `sub-${index}`, reviewId: `review-${index}`, title: `보고서 ${index}`, ruleCodes,
      reportRunId: `run-${index}`, stage: "AI_SCREENING", decision: "SUITABLE",
      legalStatus: "PENDING", reviewer: null, sentAt: "2026-12-17T10:00:00+09:00", decidedAt: null, allowedActions: [],
    }));
    const reviewFlow = { listLegalSubmissions: vi.fn().mockResolvedValue({ items, nextCursor: null }) } as unknown as ReviewFlowApi;
    render(<MemoryRouter><LegalSubmissionsPage provider={new ApiProvider({ reviewFlow })} /></MemoryRouter>);
    const badge = await screen.findByRole("img", { name: "사내 규칙 R-2" });
    expect(badge.closest(".inbox-title")).toHaveTextContent("보고서 0");
    expect(badge).toHaveAttribute("data-tip", expect.stringContaining("사내 규칙 R-2에 걸린 건"));
    expect(screen.queryByRole("columnheader", { name: "사내 규칙" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("img", { name: /사내 규칙/ })).toHaveLength(1); // 안 걸린 건은 뱃지가 없다
  });

  it("uses the legal API status labels without a separate legal verdict", async () => {
    const items = (["PENDING", "IN_REVIEW", "OPINION_SENT"] as const).map((legalStatus, index) => ({
      submissionId: `sub-${index}`, reviewId: `review-${index}`, title: `보고서 ${index}`,
      reportRunId: `run-${index}`, stage: "AI_SCREENING", decision: "SUITABLE",
      legalStatus, reviewer: null, sentAt: "2026-12-08T10:00:00+09:00",
      decidedAt: legalStatus === "OPINION_SENT" ? "2026-12-08T11:00:00+09:00" : null,
      allowedActions: [],
    }));
    const reviewFlow = { listLegalSubmissions: vi.fn().mockResolvedValue({ items, nextCursor: null }) } as unknown as ReviewFlowApi;
    render(<MemoryRouter><LegalSubmissionsPage provider={new ApiProvider({ reviewFlow })} /></MemoryRouter>);
    expect(await screen.findByText("보고서 0")).toBeInTheDocument();
    for (const label of ["검토 대기", "검토 중", "검토 의견 전송"]) {
      expect(screen.getAllByText(label).some((node) => node.closest("td"))).toBe(true);
    }
    expect(screen.queryByText("검토 완료")).not.toBeInTheDocument();
  });

  it("keeps Korean composition in legal search without page size or refresh controls", async () => {
    const items = ["홍길동 보고서", "다른 보고서"].map((title, index) => ({
      submissionId: `sub-${index}`, reviewId: `review-${index}`, title,
      reportRunId: `run-${index}`, stage: "AI_SCREENING", decision: "SUITABLE",
      legalStatus: "PENDING", reviewer: null, sentAt: "2026-12-08T10:00:00+09:00",
      decidedAt: null, allowedActions: [],
    }));
    const reviewFlow = { listLegalSubmissions: vi.fn().mockResolvedValue({ items, nextCursor: null }) } as unknown as ReviewFlowApi;
    render(<MemoryRouter><LegalSubmissionsPage provider={new ApiProvider({ reviewFlow })} /></MemoryRouter>);
    expect(await screen.findAllByRole("link", { name: "결과 보기" })).toHaveLength(2);
    const search = screen.getByRole("textbox", { name: "보고서명 또는 담당자 검색" });
    fireEvent.compositionStart(search);
    fireEvent.change(search, { target: { value: "ㅎ" } });
    expect(screen.getByText("홍길동 보고서")).toBeInTheDocument();
    expect(screen.queryByText("다른 보고서")).not.toBeInTheDocument();
    fireEvent.change(search, { target: { value: "홍길동" } });
    fireEvent.compositionEnd(search);
    expect(search).toHaveValue("홍길동");
    expect(screen.getByText("홍길동 보고서")).toBeInTheDocument();
    expect(screen.queryByText("다른 보고서")).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "담당자" })).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "의견 전송일" })).toBeInTheDocument();
    const menu = (name: string) => screen.getByRole("combobox", { name }).closest(".select-menu");
    expect(menu("의견 전송일")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "페이지당 표시수" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "새로고침" })).not.toBeInTheDocument();
    expect(menu("의견 전송일")?.previousElementSibling).toBe(menu("사내 규칙"));
    expect(menu("사내 규칙")?.previousElementSibling).toBe(menu("처리 상태"));
  });

  it("shows a downloadable review attachment in legal detail", async () => {
    vi.stubEnv("VITE_API_BASE_URL", "http://localhost:8000/api/v1");
    const reviewFlow = { getLegalSubmission: vi.fn().mockResolvedValue({
      submissionId: "sub_001", reviewId: "revw_001", title: "홍삼 광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "광고 문구",
      attachments: [{ attachmentId: "att_001", filename: "법무참고.pdf", size: 321 }],
      sender: null, sentAt: "2026-11-30T10:12:03+09:00", reportRunId: "run_001", stage: "AI_SCREENING", decision: "SUITABLE",
      report: { runId: "run_001", stage: "AI_SCREENING", version: 1, reviewedText: "광고 문구", decision: "SUITABLE", summary: "적합", improvementNote: null, findings: [] },
      legalStatus: "PENDING", reviewer: null, startedAt: null, decidedAt: null, reason: null, allowedActions: [],
    }) } as unknown as ReviewFlowApi;

    render(<MemoryRouter initialEntries={["/legal-submissions/sub_001"]}><Routes><Route path="/legal-submissions/:submissionId" element={<LegalSubmissionsPage provider={new ApiProvider({ reviewFlow })} />} /></Routes></MemoryRouter>);

    expect(await screen.findByRole("button", { name: "법무참고.pdf" })).toBeInTheDocument();
    expect(screen.getByText("작성일").nextElementSibling).toHaveTextContent("2026.11.30");
    // 12/24: 받은 시각 대신 검토 시작 시각. 아직 아무도 안 열었으면 –
    expect(screen.getByText("검토 시작일").nextElementSibling).toHaveTextContent("–");
    expect(screen.getByText("검토 대기")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /이전 문구/ })).not.toBeInTheDocument();
  });

  it.each([[[{ rule: "QUOTE_NOT_IN_AD", message: "판정 이유가 짚은 표현이 광고 문구에 없습니다.", evidenceIds: [] }], 1], [[], 0], [undefined, 0]])("marks the verdict only when the report has legal check flags (%#)", async (legalCheckFlags, count) => {
    const reviewFlow = { getLegalSubmission: vi.fn().mockResolvedValue({
      submissionId: "sub_003", reviewId: "revw_003", title: "홍삼 광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "광고 문구",
      attachments: [], sender: null, sentAt: "2026-12-17T10:12:03+09:00", reportRunId: "run_003", stage: "AI_SCREENING", decision: "SUITABLE",
      report: { runId: "run_003", stage: "AI_SCREENING", version: 1, reviewedText: "광고 문구", decision: "SUITABLE", summary: "요약", improvementNote: null, findings: [], legalCheckFlags },
      legalStatus: "PENDING", reviewer: null, startedAt: null, decidedAt: null, reason: null, allowedActions: [],
    }) } as unknown as ReviewFlowApi;

    render(<MemoryRouter initialEntries={["/legal-submissions/sub_003"]}><Routes><Route path="/legal-submissions/:submissionId" element={<LegalSubmissionsPage provider={new ApiProvider({ reviewFlow })} />} /></Routes></MemoryRouter>);

    expect((await screen.findByText("판정 결과")).parentElement).toHaveTextContent("적합");
    expect(screen.queryAllByText("법무 검토 필요")).toHaveLength(count);
  });

  it("starts a pending review without loading the whole report again", async () => {
    const detail = {
      submissionId: "sub_004", reviewId: "revw_004", title: "홍삼 광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "광고 문구",
      attachments: [], sender: null, sentAt: "2026-12-17T10:12:03+09:00", reportRunId: "run_004", stage: "AI_SCREENING", decision: "SUITABLE",
      report: { runId: "run_004", stage: "AI_SCREENING", version: 1, reviewedText: "광고 문구", decision: "SUITABLE", summary: "요약", improvementNote: null, findings: [] },
      legalStatus: "PENDING", reviewer: null, startedAt: null, decidedAt: null, reason: null, allowedActions: [],
    };
    const getLegalSubmission = vi.fn().mockResolvedValue(detail);
    const startLegalReview = vi.fn().mockResolvedValue({ submissionId: "sub_004", legalStatus: "IN_REVIEW", reviewer: { userId: "usr_9", name: "법무 담당" }, startedAt: "2026-12-18T10:00:00+09:00", allowedActions: ["SEND_OPINION"] });
    const provider = new ApiProvider({ reviewFlow: { getLegalSubmission, startLegalReview } as unknown as ReviewFlowApi });
    render(<ReviewToastProvider><MemoryRouter initialEntries={["/legal-submissions/sub_004"]}><Routes><Route path="/legal-submissions/:submissionId" element={<LegalSubmissionsPage provider={provider} />} /></Routes></MemoryRouter></ReviewToastProvider>);

    expect(await screen.findByRole("textbox", { name: "검토 의견" })).toBeInTheDocument();
    expect(startLegalReview).toHaveBeenCalledTimes(1);
    expect(getLegalSubmission).toHaveBeenCalledTimes(1); // 검토 시작 뒤 보고서를 다시 받지 않는다
    expect(screen.getAllByText("검토 중").length).toBeGreaterThan(0);
  });

  it("shows the previous version copy in legal detail for a recheck report", async () => {
    const reviewFlow = { getLegalSubmission: vi.fn().mockResolvedValue({
      submissionId: "sub_002", reviewId: "revw_002", title: "홍삼 광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "수정한 문구",
      attachments: [], sender: null, sentAt: "2026-12-01T10:12:03+09:00", reportRunId: "run_002", stage: "RA_RECHECK", decision: "SUITABLE",
      report: { runId: "run_002", stage: "RA_RECHECK", version: 2, reviewedText: "수정한 문구", decision: "SUITABLE", summary: "적합", improvementNote: null, findings: [] },
      previousReport: { version: 1, decision: "UNSUITABLE", reviewedText: "처음 문구" },
      legalStatus: "IN_REVIEW", reviewer: null, startedAt: null, decidedAt: null, reason: null, allowedActions: [],
    }) } as unknown as ReviewFlowApi;

    render(<MemoryRouter initialEntries={["/legal-submissions/sub_002"]}><Routes><Route path="/legal-submissions/:submissionId" element={<LegalSubmissionsPage provider={new ApiProvider({ reviewFlow })} />} /></Routes></MemoryRouter>);

    expect(await screen.findByRole("heading", { name: "이전 문구 v1 (1차 부적합)" })).toBeInTheDocument();
    expect(screen.getByText("처음 문구")).toBeInTheDocument();
  });

  it("filters legal inbox rows and paginates API results", async () => {
    const items = Array.from({ length: 11 }, (_, index) => ({
      submissionId: `sub_${index}`, reviewId: `revw_${index}`, title: `광고 ${index}`,
      reportRunId: "run_001", stage: "AI_SCREENING", decision: index === 10 ? "UNSUITABLE" : "SUITABLE",
      legalStatus: "PENDING", reviewer: null, sentAt: "2026-12-04T10:00:00+09:00", decidedAt: null, allowedActions: [],
    }));
    const listLegalSubmissions = vi.fn().mockResolvedValue({ items, nextCursor: null });
    const provider = new ApiProvider({ reviewFlow: { listLegalSubmissions } as unknown as ReviewFlowApi });
    render(<MemoryRouter><LegalSubmissionsPage provider={provider} /></MemoryRouter>);
    const user = userEvent.setup();
    expect(await screen.findAllByRole("link", { name: "결과 보기" })).toHaveLength(10);
    expect(screen.getByRole("button", { name: "1페이지" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: "2페이지" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "다음 페이지" }));
    expect(screen.getByRole("button", { name: "2페이지" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("광고 10")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "AI 판정" })).not.toBeInTheDocument(); // 법무로는 적합만 넘어온다
    expect(listLegalSubmissions).toHaveBeenCalledWith(expect.objectContaining({ limit: 100 }));
  });

  it("sends the evidence the lawyer checked, and warns when some is missing", async () => {
    const item = (text: string) => ({ text, registered: "1포 80ml, 30포 구성", needed: "품목제조보고서나 표시사항", evidence: null });
    const detail = {
      submissionId: "sub_001", reviewId: "revw_001", title: "여주즙", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "여주즙 80ml 30포",
      attachments: [], sender: null, sentAt: "2026-12-04T10:00:00+09:00", reportRunId: "run_001", stage: "RA_RECHECK", decision: "SUITABLE",
      report: { runId: "run_001", stage: "RA_RECHECK", version: 2, reviewedText: "여주즙 80ml 30포", decision: "SUITABLE", summary: "AI 요약", improvementNote: null, findings: [] },
      factEvidence: { confirmed: false, items: [item("80ml"), item("30포")] },
      legalStatus: "IN_REVIEW", reviewer: null, startedAt: null, decidedAt: null, reason: null, allowedActions: ["SEND_OPINION"],
    };
    const sendLegalOpinion = vi.fn().mockResolvedValue({});
    const provider = new ApiProvider({ reviewFlow: { getLegalSubmission: vi.fn().mockResolvedValue(detail), sendLegalOpinion } as unknown as ReviewFlowApi });
    render(<ReviewToastProvider><MemoryRouter initialEntries={["/legal-submissions/sub_001"]}><Routes><Route path="/legal-submissions/:submissionId" element={<LegalSubmissionsPage provider={provider} />} /></Routes></MemoryRouter></ReviewToastProvider>);
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: "80ml 증빙" }), "품목제조보고서");
    await user.type(screen.getByRole("textbox", { name: "검토 의견" }), "의견");
    await user.click(screen.getByRole("button", { name: "의견 전송" }));
    expect(screen.getByRole("alert")).toHaveTextContent("1건");
    await user.click(screen.getByRole("button", { name: "취소" }));
    await user.type(screen.getByRole("textbox", { name: "30포 증빙" }), "제품 표시사항");
    await user.click(screen.getByRole("button", { name: "의견 전송" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "전송" }));
    await waitFor(() => expect(sendLegalOpinion).toHaveBeenCalledWith("sub_001", "의견", undefined, [{ text: "80ml", evidence: "품목제조보고서" }, { text: "30포", evidence: "제품 표시사항" }]));
  });

  it("sends a legal opinion after confirmation without claiming a legal verdict", async () => {
    const detail = {
      submissionId: "sub_001", reviewId: "revw_001", title: "홍삼 광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "광고 문구",
      attachments: [], sender: null, sentAt: "2026-12-04T10:00:00+09:00", reportRunId: "run_001", stage: "AI_SCREENING", decision: "SUITABLE",
      report: { runId: "run_001", stage: "AI_SCREENING", version: 1, reviewedText: "광고 문구", decision: "SUITABLE", summary: "AI 요약", improvementNote: null, findings: [] },
      legalStatus: "IN_REVIEW", reviewer: null, startedAt: null, decidedAt: null, reason: null, allowedActions: ["SEND_OPINION"],
    };
    const getLegalSubmission = vi.fn().mockResolvedValueOnce(detail).mockResolvedValue({ ...detail, legalStatus: "OPINION_SENT", reason: "법무 의견", allowedActions: [] });
    const sendLegalOpinion = vi.fn().mockResolvedValue({});
    const provider = new ApiProvider({ reviewFlow: { getLegalSubmission, sendLegalOpinion } as unknown as ReviewFlowApi });
    render(<ReviewToastProvider><MemoryRouter initialEntries={["/legal-submissions/sub_001"]}><Routes><Route path="/legal-submissions/:submissionId" element={<LegalSubmissionsPage provider={provider} />} /></Routes></MemoryRouter></ReviewToastProvider>);
    const user = userEvent.setup();
    expect(await screen.findByRole("heading", { name: "검토한 광고 문구" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "검토 요약" })).not.toBeInTheDocument(); // 12/31: 법무 보고서도 검토 요약 칸은 뺀다
    expect(screen.queryByRole("button", { name: "적합" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "부적합" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "검토한 광고 문구" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "판단 근거 및 개선 의견" })).toBeInTheDocument();
    expect(screen.getByText("검토 요청 · 1차 적합")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "의견 전송" })).toBeDisabled();
    await user.type(screen.getByRole("textbox", { name: "검토 의견" }), "법무 의견");
    await user.click(screen.getByRole("button", { name: "의견 전송" }));
    expect(screen.getByRole("dialog", { name: "검토 의견을 전송할까요?" })).toHaveTextContent("법무 의견");
    await user.click(screen.getByRole("button", { name: "전송" }));
    await waitFor(() => expect(sendLegalOpinion).toHaveBeenCalledWith("sub_001", "법무 의견"));
    expect(await screen.findByRole("status")).toHaveTextContent("법무 검토 의견을 전송했습니다.");
    expect(screen.getByText("법무 검토 의견을 전송했습니다.").closest(".toast")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "보낸 의견" })).toBeInTheDocument();
    expect(screen.getByText("검토 의견 전송 ·", { exact: false })).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "검토 의견" })).not.toBeInTheDocument();
  });
});
