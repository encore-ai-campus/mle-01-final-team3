import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider } from "../api/apiProvider";
import { parseReportVersions } from "../api/reviewFlowTypes";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import type { LibraryApi } from "../api/libraryApi";
import { ReviewToastProvider } from "../components/ui/ReviewToast";
import { LegalSubmissionsPage } from "./LegalSubmissionsPage";
import { ReviewDetailRoute } from "./ReviewDetailRoute";
import { ReviewInbox } from "./ReviewInbox";

const LAW = "426e03491e10c123:A008:P001";
const person = { userId: "usr_1", name: "마케팅 담당자 A" };
const reviewer = { userId: "usr_9", name: "법무 담당자 A" };
const report = (version: number, decision: "SUITABLE" | "UNSUITABLE", reviewedText: string) => ({
  runId: `run_${version}`, stage: version === 1 ? "AI_SCREENING" : "RA_RECHECK", version, reviewedText, decision, summary: `${version}차 요약`, improvementNote: null, findings: [], legalCheckFlags: [],
});
const legalInfo = (id: string, legalStatus: string, reason: string | null) => ({ submissionId: id, legalStatus, reviewer, sentAt: "2026-12-15T16:05:00+09:00", decidedAt: reason ? "2026-12-15T17:00:00+09:00" : null, reason });
const versions = () => parseReportVersions({
  reviewId: "revw_1", title: "현미 누룽지 광고", productCategory: "GENERAL_FOOD", author: person, latestVersion: 3,
  items: [
    { ...report(3, "SUITABLE", "바삭한 현미 누룽지"), createdAt: "2026-12-16T10:00:00+09:00", legal: legalInfo("sub_3", "IN_REVIEW", null) },
    { ...report(2, "SUITABLE", "가볍게 즐기는 현미 누룽지"), createdAt: "2026-12-15T16:05:00+09:00", legal: legalInfo("sub_2", "OPINION_SENT", "맛을 설명하는 표현을 권합니다.") },
    { ...report(1, "UNSUITABLE", "다이어트에 좋은 현미 누룽지"), createdAt: "2026-12-15T15:40:00+09:00", legal: null },
  ],
});
const submissionRow = (id: string, reviewId: string, title: string, version: number, legalStatus = "IN_REVIEW") => ({
  submissionId: id, reviewId, title, version, reportRunId: `run_${version}`, stage: "RA_RECHECK", decision: "SUITABLE", legalStatus, reviewer, sentAt: `2026-12-1${version + 3}T10:00:00+09:00`, decidedAt: null, allowedActions: [],
});
const submission = {
  submissionId: "sub_3", reviewId: "revw_1", title: "현미 누룽지 광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "바삭한 현미 누룽지", attachments: [],
  sender: person, sentAt: "2026-12-16T10:00:00+09:00", reportRunId: "run_3", stage: "RA_RECHECK", decision: "SUITABLE", report: report(3, "SUITABLE", "바삭한 현미 누룽지"), previousReport: null,
  legalStatus: "IN_REVIEW", reviewer, startedAt: null, decidedAt: null, reason: null, allowedActions: ["SEND_OPINION"],
};
const event = (seq: number, step: string, data: unknown) => ({ seq, step, status: "DONE", occurredAt: "2026-12-16T10:00:00+09:00", data });
const events = {
  runId: "run_3", runStatus: "SUCCEEDED", lastSeq: 1,
  items: [event(1, "EVIDENCE_SELECTED", { selected: [{ chunkId: LAW, kind: "LAW", title: "식품 등의 표시ㆍ광고에 관한 법률" }, { chunkId: "case1:C1", kind: "CASE", title: "위반 사례집" }] })],
};

function open(path: string, flow: object, library?: object) {
  const provider = new ApiProvider({ reviewFlow: flow as ReviewFlowApi, library: library as LibraryApi | undefined });
  render(<ReviewToastProvider><MemoryRouter initialEntries={[path]}><Routes>
    <Route path="/reviews" element={<ReviewInbox provider={provider} mode="marketing" />} />
    <Route path="/reviews/:reviewId" element={<ReviewDetailRoute provider={provider} workflowRole="marketing" />} />
    <Route path="/legal-submissions" element={<LegalSubmissionsPage provider={provider} />} />
    <Route path="/legal-submissions/:submissionId" element={<LegalSubmissionsPage provider={provider} />} />
  </Routes></MemoryRouter></ReviewToastProvider>);
  return userEvent.setup();
}

describe("버전 이력", () => {
  it("unfolds older versions with the legal opinion in the legal inbox and keeps one row per review", async () => {
    const getSubmissionVersions = vi.fn(async () => versions());
    const user = open("/legal-submissions", { getSubmissionVersions, listLegalSubmissions: vi.fn().mockResolvedValue({
      items: [submissionRow("sub_3", "revw_1", "현미 누룽지 광고", 3), submissionRow("sub_2", "revw_1", "현미 누룽지 광고", 2, "OPINION_SENT"), submissionRow("sub_9", "revw_9", "곡물 바 광고", 1)], nextCursor: null,
    }) });
    expect(await screen.findAllByRole("link", { name: "결과 보기" })).toHaveLength(2); // 예전 요청(sub_2)은 이전 버전으로 들어간다
    const toggles = screen.getAllByRole("button", { name: /이전 버전/ });
    expect(toggles).toHaveLength(1); // 한 번만 심의한 건에는 화살표가 없다
    await user.click(toggles[0]);
    const list = await screen.findByRole("list", { name: "이전 버전" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    expect(within(list).getByText("법무팀 의견: 맛을 설명하는 표현을 권합니다.")).toBeInTheDocument();
    expect(within(list).getByRole("link", { name: "v1 보고서 보기" })).toHaveAttribute("href", "/legal-submissions/sub_3?version=1");
    await user.click(toggles[0]);
    expect(screen.queryByRole("list", { name: "이전 버전" })).not.toBeInTheDocument();
    await user.click(toggles[0]);
    expect(await screen.findByRole("list", { name: "이전 버전" })).toBeInTheDocument();
    expect(getSubmissionVersions).toHaveBeenCalledTimes(1); // 다시 펼치면 받아 둔 것을 쓴다
  });

  it("offers a retry when older versions fail to load", async () => {
    const getSubmissionVersions = vi.fn().mockRejectedValue(new Error("x"));
    const user = open("/legal-submissions", { getSubmissionVersions, listLegalSubmissions: vi.fn().mockResolvedValue({ items: [submissionRow("sub_3", "revw_1", "현미 누룽지 광고", 3)], nextCursor: null }) });
    await user.click(await screen.findByRole("button", { name: /이전 버전/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("이전 버전을 불러오지 못했습니다.");
    getSubmissionVersions.mockResolvedValue(versions());
    await user.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(await screen.findByRole("list", { name: "이전 버전" })).toBeInTheDocument();
  });

  it("loads older versions ahead, two at a time, so unfolding needs no new request", async () => {
    const done: Array<() => void> = [];
    const getSubmissionVersions = vi.fn<(id: string) => Promise<unknown>>(() => new Promise((resolve) => { done.push(() => resolve(versions())); }));
    const user = open("/legal-submissions", { getSubmissionVersions, listLegalSubmissions: vi.fn().mockResolvedValue({
      items: [submissionRow("sub_a", "revw_a", "가 광고", 3), submissionRow("sub_b", "revw_b", "나 광고", 3), submissionRow("sub_c", "revw_c", "다 광고", 3), submissionRow("sub_d", "revw_d", "라 광고", 1)], nextCursor: null,
    }) });
    await waitFor(() => expect(getSubmissionVersions).toHaveBeenCalledTimes(2));
    done[0]();
    await waitFor(() => expect(getSubmissionVersions).toHaveBeenCalledTimes(3));
    done[1](); done[2]();
    await user.click(screen.getByRole("button", { name: /가 광고 이전 버전/ }));
    expect(await screen.findByRole("list", { name: "이전 버전" })).toBeInTheDocument();
    expect(getSubmissionVersions.mock.calls.map(([id]) => id)).toEqual(["sub_a", "sub_b", "sub_c"]); // 이전 버전이 없는 건은 받지 않는다
  });

  it("compares side by side while keeping the opinion being written", async () => {
    const user = open("/legal-submissions/sub_3", { getLegalSubmission: vi.fn().mockResolvedValue(submission), getSubmissionVersions: vi.fn(async () => versions()), getRunEvents: vi.fn().mockResolvedValue(events) });
    await user.type(await screen.findByRole("textbox", { name: "검토 의견" }), "쓰던 의견");
    await user.click(screen.getByRole("button", { name: "이전 버전과 나란히 보기" }));
    const old = await screen.findByRole("article", { name: "이전 버전 보고서" });
    // 의견란은 바깥에 떠 있지 않고 보고 있는(최신) 버전 보고서 맨 아래에 들어간다
    const current = screen.getByRole("article", { name: "보고 있는 보고서" });
    expect(within(current).getByRole("textbox", { name: "검토 의견" })).toHaveValue("쓰던 의견");
    expect(within(old).queryByRole("textbox", { name: "검토 의견" })).not.toBeInTheDocument();
    expect(screen.queryByRole("complementary", { name: "검토 의견" })).not.toBeInTheDocument();
    expect(old).toHaveTextContent("가볍게 즐기는 현미 누룽지");
    expect(old).toHaveTextContent("맛을 설명하는 표현을 권합니다.");
    await user.click(screen.getByRole("button", { name: "v1" }));
    expect(screen.getByRole("article", { name: "이전 버전 보고서" })).toHaveTextContent("다이어트에 좋은 현미 누룽지");
    expect(screen.getByRole("textbox", { name: "검토 의견" })).toHaveValue("쓰던 의견");
    await user.click(screen.getByRole("button", { name: "이전 버전 닫기" }));
    expect(screen.queryByRole("article", { name: "이전 버전 보고서" })).not.toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "검토 의견" })).toHaveValue("쓰던 의견");
  });

  it("opens an old version read-only without starting the legal review", async () => {
    const startLegalReview = vi.fn(), getLegalSubmission = vi.fn(), downloadReport = vi.fn().mockRejectedValue(new Error("no pdf"));
    const user = open("/legal-submissions/sub_3?version=1", { startLegalReview, getLegalSubmission, downloadReport, getSubmissionVersions: vi.fn(async () => versions()), getRunEvents: vi.fn().mockResolvedValue(events) });
    expect(await screen.findByText("이전 버전(v1) 보고서입니다.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "최신 버전(v3) 보기" })).toHaveAttribute("href", "/legal-submissions/sub_3");
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(startLegalReview).not.toHaveBeenCalled();
    expect(getLegalSubmission).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "PDF 저장" }));
    expect(downloadReport).toHaveBeenCalledWith("revw_1", "sub_3", 1);
  });

  it("shows marketing the old version by review id", async () => {
    const getReviewVersions = vi.fn(async () => versions());
    open("/reviews/revw_1?version=2", { getReviewVersions, getRunEvents: vi.fn().mockResolvedValue(events) });
    expect(await screen.findByText("이전 버전(v2) 보고서입니다.")).toBeInTheDocument();
    expect(getReviewVersions).toHaveBeenCalledWith("revw_1");
    expect(screen.getByRole("link", { name: "최신 버전(v3) 보기" })).toHaveAttribute("href", "/reviews/revw_1");
  });
});

describe("근거 검토표의 법령 원문", () => {
  const openTrace = async (getLaw: ReturnType<typeof vi.fn>) => {
    const user = open("/legal-submissions/sub_3", { getLegalSubmission: vi.fn().mockResolvedValue(submission), getRunEvents: vi.fn().mockResolvedValue(events) }, { getLaw });
    await user.click(await screen.findByRole("tab", { name: "AI 탐색 과정" }));
    return user;
  };

  it("opens the law text in a popup and only for laws", async () => {
    const row = { provisionId: LAW, ref: "제8조제1항", heading: "", text: "① 누구든지 다음 각 호의 표시 또는 광고를 하여서는 아니 된다.", depth: 1, groupId: "g" };
    const getLaw = vi.fn().mockResolvedValue({ provision: { ...row, documentId: "d", docTitle: "식품 등의 표시ㆍ광고에 관한 법률", docKind: "LAW" }, rows: [row] });
    const user = await openTrace(getLaw);
    const buttons = await screen.findAllByTitle("법령 원문 보기");
    expect(buttons).toHaveLength(1); // 사례는 자료실에 없어 누를 수 없다
    await user.click(buttons[0]);
    expect(await screen.findByText(row.text)).toBeInTheDocument();
    expect(getLaw).toHaveBeenCalledWith(LAW);
    await user.click(screen.getByRole("button", { name: "닫기" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("tab", { name: "AI 탐색 과정" })).toHaveAttribute("aria-selected", "true");
  });

  it("explains when the library does not hold the provision", async () => {
    const user = await openTrace(vi.fn().mockRejectedValue({ kind: "http", statusCode: 404, message: "없음" }));
    await user.click(await screen.findByTitle("법령 원문 보기"));
    expect(await screen.findByRole("alert")).toHaveTextContent("자료실에 원문이 없는 근거입니다.");
  });
});
