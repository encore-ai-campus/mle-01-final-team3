import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiProvider } from "./apiProvider";
import { FixtureProvider } from "./fixtureProvider";
import type { ReviewFlowApi } from "./reviewFlowApi";

describe("data providers", () => {
  afterEach(() => vi.useRealTimers());
  it("loads every recent notification page and stops at the first older page", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-07T12:00:00+09:00"));
    const recent = (id: string, createdAt: string) => ({ notificationId: id, type: "SUBMISSION_RECEIVED", message: id, target: "sub_001", createdAt, readAt: null });
    const listNotifications = vi.fn().mockImplementation(async (query?: { cursor?: string }) => {
      if (!query?.cursor) return { items: [recent("first", "2026-12-07T10:00:00+09:00")], nextCursor: "page-2" };
      if (query.cursor === "page-2") return { items: [recent("second", "2026-12-06T10:00:00+09:00"), recent("old", "2026-11-20T10:00:00+09:00")], nextCursor: "page-3" };
      throw new Error("older pages should not be requested");
    });
    const provider = new ApiProvider({ reviewFlow: { listNotifications } as unknown as ReviewFlowApi });
    const result = await provider.listNotifications(true);
    expect(result).toMatchObject({ status: "ready", data: { notifications: [{ id: "first" }, { id: "second" }] } });
    expect(listNotifications).toHaveBeenCalledTimes(2);
    expect(listNotifications).toHaveBeenNthCalledWith(2, { cursor: "page-2" });
  });
  it("loads and marks backend notifications through the API provider", async () => {
    const markNotificationsRead = vi.fn().mockResolvedValue(undefined);
    const listNotifications = vi.fn().mockResolvedValue({
      items: [{ notificationId: "ntf_001", type: "SUBMISSION_RECEIVED", message: "새 검토 요청", target: "sub_001", createdAt: "2026-12-01T09:00:00+09:00", readAt: null }], nextCursor: null,
    });
    const provider = new ApiProvider({ reviewFlow: { listNotifications, markNotificationsRead } as unknown as ReviewFlowApi });
    const list = await provider.listNotifications();
    const read = await provider.markNotificationsRead();
    expect(list).toMatchObject({ status: "ready", data: { notifications: [{ id: "ntf_001", title: "검토 요청 접수", read: false }] } });
    expect(read.status).toBe("ready");
    expect(markNotificationsRead).toHaveBeenCalledOnce();
    expect(listNotifications).toHaveBeenCalledTimes(2);
  });
  it("returns not-configured when no verified API contract is supplied", async () => {
    const result = await new ApiProvider().getDashboard();

    expect(result.status).toBe("not-configured");
  });

  it("maps v5.3 review-flow list and detail responses through the provider", async () => {
    const detail = {
      reviewId: "revw_001", title: "홍삼 광고", productCategory: "GENERAL_FOOD", channel: "DETAIL_PAGE", mainIngredients: ["홍삼"], text: "광고 문구",
      author: { userId: "usr_001", name: "마케팅 담당자" }, createdAt: "2026-11-30T10:12:03+09:00", runStatus: "SUCCEEDED", latestRunId: "run_001",
      report: { runId: "run_001", stage: "AI_SCREENING", version: 3, reviewedText: "광고 문구", decision: "UNSUITABLE", summary: "검토 요약", improvementNote: null, findings: [{ sentenceId: "s1", text: "광고 문구", decision: "UNSUITABLE", rationale: "근거", violationCode: "3", sources: [{ title: "법령", reference: "제8조", url: null, lawText: null, noticeNo: null, effectiveDate: null }], referenceCases: [], alternativeText: null }] },
      previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: ["RUN_RA"],
    };
    const reviewFlow = {
      listReviews: async () => ({ items: [{ reviewId: "revw_001", title: "홍삼 광고", version: 3, productCategory: "GENERAL_FOOD", author: { userId: "usr_001", name: "마케팅 담당자" }, stage: "RA_RECHECK", decision: "UNSUITABLE", result: "UNSUITABLE", runStatus: "SUCCEEDED", latestRunId: "run_001", reportRunId: "run_001", legalStatus: null, submissionId: null, closeType: null, createdAt: "2026-11-30T10:00:00+09:00", updatedAt: "2026-11-30T10:12:03+09:00", sentAt: null, decidedAt: null, closedAt: null, allowedActions: ["RUN_RA"] }], nextCursor: "cursor-2" }),
      getReview: async () => detail,
    } as unknown as ReviewFlowApi;
    const provider = new ApiProvider({ reviewFlow });

    const list = await provider.listReviews({});
    const mappedDetail = await provider.getReviewDetail("revw_001");
    const report = await provider.getReviewReport("revw_001", "first-review");

    expect(list).toMatchObject({ status: "ready", data: [{ id: "revw_001", title: "홍삼 광고", judgment: "rejected", version: 3, stage: "RA_RECHECK", allowedActions: ["RUN_RA"] }] });
    expect(mappedDetail).toMatchObject({ status: "ready", data: { id: "revw_001", copy: "광고 문구", status: "marketing-completed-rejected", report: { version: 3 }, allowedActions: ["RUN_RA"] } });
    expect(report).toMatchObject({ status: "ready", data: { stage: "first-review", version: 3, decision: "UNSUITABLE", findings: [{ phrase: "광고 문구" }] } });
  });

  it("starts a pending legal submission through the backend action", async () => {
    const startLegalReview = vi.fn(async () => ({ submissionId: "sub_001", legalStatus: "IN_REVIEW" }));
    const getReview = vi.fn();
    const reviewFlow = {
      getReview,
      getLegalSubmission: async () => ({
        submissionId: "sub_001", reviewId: "revw_001", title: "광고", productCategory: "GENERAL_FOOD", channel: "DETAIL_PAGE", mainIngredients: [], text: "문구",
        sender: { userId: "usr_001", name: "담당자" }, sentAt: "2026-12-01T09:00:00+09:00", reportRunId: "run_001", stage: "AI_SCREENING", decision: "SUITABLE",
        report: { runId: "run_001", stage: "AI_SCREENING", version: 1, reviewedText: "문구", decision: "SUITABLE", summary: "적합", improvementNote: null, findings: [] },
        legalStatus: "IN_REVIEW", reviewer: null, startedAt: "2026-12-01T09:00:00+09:00", decidedAt: null, reason: null, allowedActions: ["SEND_OPINION"],
      }),
      startLegalReview,
    } as unknown as ReviewFlowApi;

    const result = await new ApiProvider({ reviewFlow }).performReviewAction({ reviewId: "sub_001", action: "start-legal-review", role: "legal" });

    expect(startLegalReview).toHaveBeenCalledWith("sub_001");
    expect(getReview).not.toHaveBeenCalled();
    expect(result).toMatchObject({ status: "ready", data: { id: "sub_001", legal: { submissionId: "sub_001" } } });
  });


  it("maps legacy list filters to valid v5.3 query values", async () => {
    let received: unknown;
    const reviewFlow = { listReviews: async (query: unknown) => { received = query; return { items: [], nextCursor: null }; } } as unknown as ReviewFlowApi;
    const provider = new ApiProvider({ reviewFlow });

    await provider.listReviews({ search: "광고", processingStatus: "legal-in-progress", cursor: "cursor-2", productCategory: "GENERAL_FOOD", stage: "LEGAL_REVIEW", action: "SEND_OPINION" });

    expect(received).toEqual({ q: "광고", decision: undefined, legalStatus: "IN_REVIEW", author: undefined, cursor: "cursor-2", productCategory: "GENERAL_FOOD", stage: "LEGAL_REVIEW", result: undefined, action: "SEND_OPINION" });
  });

  it("maps malformed API payloads to a typed error", async () => {
    const provider = new ApiProvider({
      contract: {
        getDashboard: async () => ({ unexpected: true }),
      },
    });

    const result = await provider.getDashboard();

    expect(result.status).toBe("error");
    if (result.status === "error") {
      expect(result.error.kind).toBe("invalid-payload");
    }
  });

  it("returns the selected Artifact scenario from the fixture provider", async () => {
    const provider = new FixtureProvider("LG-34");

    const result = await provider.listNotifications();

    expect(result.status).toBe("ready");
    if (result.status === "ready") {
      expect(result.data.scenarioId).toBe("LG-34");
    }
  });

  it("keeps the submitted reason available when a decision fails", async () => {
    const provider = new FixtureProvider("LG-22");
    const reason = "광고 문구의 확인이 필요합니다.";

    const result = await provider.submitDecision({
      reviewId: "fixture-review-22",
      decision: "rejected",
      reason,
    });

    expect(result.status).toBe("error");
    if (result.status === "error") {
      expect(result.error.details).toEqual({ reason });
    }
  });

  it("provides screenshot-oriented dashboard data and status entry points", async () => {
    const dashboard = await new FixtureProvider("LG-1").getDashboard();
    const waitingReviews = await new FixtureProvider("LG-5").listReviews({});
    const inProgressReviews = await new FixtureProvider("LG-6").listReviews({});

    expect(dashboard).toMatchObject({ status: "ready", data: { role: "LEGAL", metrics: [{ value: 14 }, { value: 3 }], tasks: [{ id: "pending", count: 9 }] } });
    expect(waitingReviews.status).toBe("ready");
    expect(inProgressReviews.status).toBe("ready");
    if (waitingReviews.status === "ready" && inProgressReviews.status === "ready") {
      expect(waitingReviews.data[0]?.status).toBe("waiting");
      expect(inProgressReviews.data[0]?.status).toBe("in-progress");
    }
  });

  it("updates only editable review fields and persists workflow actions", async () => {
    const provider = new FixtureProvider("LG-1");
    const updated = await provider.updateReview("fixture-review-1", { title: "수정된 광고", category: "일반식품", copy: "수정된 상세 내용" });
    const approved = await provider.performReviewAction({ reviewId: "fixture-review-1", action: "request-second-review" });
    const detail = await provider.getReviewDetail("fixture-review-1");

    expect(updated).toMatchObject({ status: "ready", data: { title: "수정된 광고", category: "일반식품" } });
    expect(approved).toMatchObject({ status: "ready", data: { status: "second-review-completed", judgment: "approved" } });
    expect(detail).toMatchObject({ status: "ready", data: { title: "수정된 광고", copy: "수정된 상세 내용", status: "second-review-completed", judgment: "approved" } });
  });

  it("uses the marketing/legal status flow and two report types", async () => {
    const provider = new FixtureProvider("LG-1");

    const marketingRejected = await provider.getReviewDetail("fixture-review-1");
    expect(marketingRejected).toMatchObject({ status: "ready", data: { status: "marketing-completed-rejected", judgment: "rejected" } });

    const cancelled = await provider.performReviewAction({ reviewId: "fixture-review-1", action: "cancel-review", role: "marketing" });
    expect(cancelled).toMatchObject({ status: "ready", data: { status: "marketing-cancelled" } });

    const marketingApproved = await provider.getReviewDetail("fixture-review-2");
    expect(marketingApproved).toMatchObject({ status: "ready", data: { status: "marketing-completed-approved", judgment: "approved" } });
    await provider.performReviewAction({ reviewId: "fixture-review-2", action: "request-legal-review", role: "marketing" });
    const pending = await provider.getReviewDetail("fixture-review-2");
    expect(pending).toMatchObject({ status: "ready", data: { status: "legal-pending" } });

    const forbidden = await provider.performReviewAction({ reviewId: "fixture-review-2", action: "complete-legal-approved", role: "marketing", legalOpinion: "검토 의견" });
    expect(forbidden).toMatchObject({ status: "error" });

    const missingOpinion = await provider.performReviewAction({ reviewId: "fixture-review-2", action: "complete-legal-approved", role: "legal", legalOpinion: "   " });
    expect(missingOpinion).toMatchObject({ status: "error" });

    const approved = await provider.performReviewAction({ reviewId: "fixture-review-2", action: "complete-legal-approved", role: "legal", legalOpinion: "표현상 문제가 없어 승인합니다." });
    expect(approved).toMatchObject({ status: "ready", data: { status: "legal-completed-approved", legalOpinion: "표현상 문제가 없어 승인합니다." } });

    const report = await provider.getReviewReport("fixture-review-2", "legal");
    expect(report).toMatchObject({ status: "ready", data: { title: "[법무]광고 문구 검토 보고서", stage: "legal" } });
    if (report.status === "ready") expect(report.data.references).toEqual([{ id: "fixture-review-2", label: "[마케팅]광고 문구 검토 보고서", stage: "marketing" }]);
  });

  it("keeps a legal review in progress when a legal user closes it", async () => {
    const provider = new FixtureProvider("LG-1");

    const result = await provider.performReviewAction({ reviewId: "fixture-review-3", action: "close-review", role: "legal" });

    expect(result).toMatchObject({ status: "ready", data: { status: "legal-in-progress" } });
  });

  it("records legal review outcomes for revision or continuation", async () => {
    const invalidSourceProvider = new FixtureProvider("LG-1");
    const invalidSource = await invalidSourceProvider.performReviewAction({ reviewId: "fixture-review-2", action: "complete-legal-continuable", role: "legal", legalOpinion: "아직 법무 검토 대상이 아닙니다." });
    expect(invalidSource).toMatchObject({ status: "error" });

    const needsRevisionProvider = new FixtureProvider("LG-1");
    await needsRevisionProvider.performReviewAction({ reviewId: "fixture-review-2", action: "request-legal-review", role: "marketing" });

    const forbidden = await needsRevisionProvider.performReviewAction({ reviewId: "fixture-review-2", action: "complete-legal-needs-revision", role: "marketing", legalOpinion: "보완이 필요합니다." });
    expect(forbidden).toMatchObject({ status: "error" });

    const missingOpinion = await needsRevisionProvider.performReviewAction({ reviewId: "fixture-review-2", action: "complete-legal-needs-revision", role: "legal", legalOpinion: "   " });
    expect(missingOpinion).toMatchObject({ status: "error" });

    const needsRevision = await needsRevisionProvider.performReviewAction({ reviewId: "fixture-review-2", action: "complete-legal-needs-revision", role: "legal", legalOpinion: "보완이 필요합니다." });
    expect(needsRevision).toMatchObject({ status: "ready", data: { status: "legal-completed-needs-revision", judgment: "rejected", legalOpinion: "보완이 필요합니다." } });

    const continuableProvider = new FixtureProvider("LG-1");
    await continuableProvider.performReviewAction({ reviewId: "fixture-review-2", action: "request-legal-review", role: "marketing" });
    const continuable = await continuableProvider.performReviewAction({ reviewId: "fixture-review-2", action: "complete-legal-continuable", role: "legal", legalOpinion: "진행 가능합니다." });
    expect(continuable).toMatchObject({ status: "ready", data: { status: "legal-completed-continuable", judgment: "approved", legalOpinion: "진행 가능합니다." } });
  });
});
