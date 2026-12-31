import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiCheckProvider, FixtureCheckProvider } from "./checkProvider";
import { FixtureProvider } from "./fixtureProvider";
import { createFixtureWorkflowStore } from "./fixtureWorkflowStore";

describe("CheckDataProvider", () => {
  afterEach(() => vi.unstubAllEnvs());
  it("does not claim API operations succeeded without a verified contract", async () => {
    const provider = new ApiCheckProvider();
    const input = {
      title: "광고 초안",
      productType: "general-food" as const,
      ingredient: "원료",
      channel: "상세페이지",
      copy: "광고 문구",
      attachments: [],
    };

    await expect(provider.getResult("check-1")).resolves.toMatchObject({ status: "not-configured" });
    await expect(provider.saveDraft(input)).resolves.toMatchObject({ status: "not-configured" });
    await expect(provider.startCheck(input)).resolves.toMatchObject({ status: "not-configured" });
    await expect(provider.getProgress("check-1")).resolves.toMatchObject({ status: "not-configured" });
    await expect(provider.requestRecommendation("check-1")).resolves.toMatchObject({ status: "not-configured" });
    await expect(provider.requestAdCheck(input)).resolves.toMatchObject({ status: "not-configured" });
  });

  it("uploads selected files before creating the backend review", async () => {
    const uploadAttachment = vi.fn().mockResolvedValue({ attachmentId: "att-1", filename: "evidence.pdf", size: 10 });
    const createReview = vi.fn().mockResolvedValue({ reviewId: "review-1", runId: "run-1", stage: "AI_SCREENING", runStatus: "QUEUED", location: null });
    const provider = new ApiCheckProvider(null, { uploadAttachment, createReview } as never);
    const file = new File(["evidence"], "evidence.pdf", { type: "application/pdf" });

    await expect(provider.startCheck({ title: "광고", productType: "general-food", ingredient: "원료", channel: "SNS", copy: "문구", attachments: [], attachmentFiles: [file] })).resolves.toMatchObject({ status: "ready", data: { checkId: "review-1" } });
    expect(uploadAttachment).toHaveBeenCalledWith(file);
    expect(createReview).toHaveBeenCalledWith(expect.objectContaining({ channel: "SNS", attachmentIds: ["att-1"] }));
  });

  it("keeps review attachments in the check result with download links", async () => {
    vi.stubEnv("VITE_API_BASE_URL", "http://localhost:8000/api/v1");
    const getReview = vi.fn().mockResolvedValue({
      reviewId: "review-1", title: "광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "문구", author: null,
      createdAt: "2026-11-30", runStatus: "SUCCEEDED", latestRunId: null, report: null, previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: [],
      attachments: [{ attachmentId: "att-1", filename: "근거자료.pdf", size: 12 }],
    });
    const provider = new ApiCheckProvider(null, { getReview } as never);

    await expect(provider.getResult("review-1")).resolves.toMatchObject({ status: "ready", data: {
      attachments: [{ id: "att-1", name: "근거자료.pdf", size: 12, downloadUrl: "http://localhost:8000/api/v1/attachments/att-1" }],
    } });
  });

  it("sends the recognition number for functional food only", async () => {
    const createReview = vi.fn().mockResolvedValue({ reviewId: "review-1", runId: "run-1", stage: "AI_SCREENING", runStatus: "QUEUED", location: null });
    const provider = new ApiCheckProvider(null, { uploadAttachment: vi.fn(), createReview } as never);
    const input = { title: "광고", productType: "health-functional-food" as const, recognitionNo: " 제2023-40호 ", ingredient: "원료", channel: "SNS", copy: "문구", attachments: [] };

    await provider.startCheck(input);
    expect(createReview).toHaveBeenCalledWith(expect.objectContaining({ recognitionNo: "제2023-40호" }));
    await provider.startCheck({ ...input, productType: "general-food" });
    expect(createReview).toHaveBeenLastCalledWith(expect.not.objectContaining({ recognitionNo: expect.any(String) }));
  });

  it("sends net weight and shelf life only when they are filled in", async () => {
    const createReview = vi.fn().mockResolvedValue({ reviewId: "review-1", runId: "run-1", stage: "AI_SCREENING", runStatus: "QUEUED", location: null });
    const provider = new ApiCheckProvider(null, { uploadAttachment: vi.fn(), createReview } as never);
    const input = { title: "두부", productType: "general-food" as const, ingredient: "대두(국산), 혼합제제(정제염, 탄산칼슘)", netWeight: " 400g ", shelfLife: "제조일로부터 6개월", channel: "SNS", copy: "문구", attachments: [] };

    await provider.startCheck(input);
    expect(createReview).toHaveBeenCalledWith(expect.objectContaining({ netWeight: "400g", shelfLife: "제조일로부터 6개월", mainIngredients: ["대두(국산)", "혼합제제(정제염, 탄산칼슘)"] }));
    await provider.startCheck({ ...input, netWeight: "", shelfLife: "  " });
    const last = createReview.mock.calls.at(-1)?.[0];
    expect(last).not.toHaveProperty("netWeight");
    expect(last).not.toHaveProperty("shelfLife");
  });

  it("maps children's preferred food to the backend category", async () => {
    const createReview = vi.fn().mockResolvedValue({ reviewId: "review-1", runId: "run-1", stage: "AI_SCREENING", runStatus: "QUEUED", location: null });
    const provider = new ApiCheckProvider(null, { createReview } as never);
    await provider.startCheck({ title: "광고", productType: "children-preferred-food", ingredient: "", channel: "배너", copy: "문구", attachments: [] });
    expect(createReview).toHaveBeenCalledWith(expect.objectContaining({ productCategory: "CHILDREN_PREFERRED_FOOD", channel: "BANNER" }));
  });

  it("does not resend an automatically created legal request", async () => {
    const requestLegalReview = vi.fn();
    const getReview = vi.fn().mockResolvedValue({ reviewId: "review-1", title: "광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "문구", author: null, createdAt: "2026-11-30", runStatus: "SUCCEEDED", latestRunId: null, report: null, previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: [] });
    const provider = new ApiCheckProvider(null, { getReview, requestLegalReview } as never);

    await expect(provider.performMarketingAction({ checkId: "review-1", reviewId: "review-1", action: "request-legal-review" })).resolves.toMatchObject({ status: "ready" });
    expect(requestLegalReview).not.toHaveBeenCalled();
  });

  it.each(["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"] as const)("maps backend %s progress state", async (runStatus) => {
    const getReview = vi.fn().mockResolvedValue({
      reviewId: "review-1", title: "광고 검토", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "광고 문구", author: null,
      createdAt: "2026-12-01T09:00:00+09:00", runStatus, latestRunId: "run-1", report: null, previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: [],
    });
    const getRun = vi.fn().mockResolvedValue({
      reviewId: "review-1", runId: "run-1", stage: "AI_SCREENING", runStatus, attempt: 1, updatedAt: "2026-12-01T09:01:00+09:00", startedAt: null, finishedAt: null,
      error: runStatus === "FAILED" ? { code: "RUN_FAILED", message: "분석 서비스 응답 실패", retryable: true } : null,
    });
    const provider = new ApiCheckProvider(null, { getReview, getRun } as never);

    const progress = await provider.getProgress("review-1");

    expect(progress).toMatchObject({ status: "ready", data: { id: "review-1", runStatus } });
    if (progress.status === "ready" && runStatus === "FAILED") {
      expect(progress.data.error).toEqual({ code: "RUN_FAILED", message: "분석 서비스 응답 실패", retryable: true });
    }
    expect(getRun).toHaveBeenCalledWith("run-1");
  });

  it("returns an active screening immediately instead of waiting for Agent completion", async () => {
    const getReview = vi.fn().mockResolvedValue({ reviewId: "review-1", title: "광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "문구", createdAt: "2026-12-07", runStatus: "RUNNING", latestRunId: "run-1", report: null, suggestion: null, legal: null, attachments: [] });
    const getRun = vi.fn().mockResolvedValue({ runId: "run-1", reviewId: "review-1", stage: "AI_SCREENING", runStatus: "RUNNING", error: null });
    const result = await new ApiCheckProvider(null, { getReview, getRun } as never).getResult("review-1");
    expect(result).toMatchObject({ status: "ready", data: { runStatus: "RUNNING", reportReady: false } });
    expect(getRun).toHaveBeenCalledTimes(1);
  });

  it("preserves the backend failure message without inventing a judgment", async () => {
    const getReview = vi.fn().mockResolvedValue({ reviewId: "review-1", title: "광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "문구", createdAt: "2026-12-07", runStatus: "FAILED", latestRunId: "run-1", report: null, suggestion: null, legal: null, attachments: [] });
    const getRun = vi.fn().mockResolvedValue({ runId: "run-1", reviewId: "review-1", stage: "AI_SCREENING", runStatus: "FAILED", error: { code: "RUN_TIMEOUT", message: "검토 시간이 초과되었습니다.", retryable: true } });
    const result = await new ApiCheckProvider(null, { getReview, getRun } as never).getResult("review-1");
    expect(result).toMatchObject({ status: "ready", data: { runStatus: "FAILED", reportReady: false, runError: { code: "RUN_TIMEOUT", message: "검토 시간이 초과되었습니다." } } });
  });

  it("waits for the recheck report instead of showing the previous report", async () => {
    const oldReport = { runId: "run-1", stage: "AI_SCREENING", version: 1, reviewedText: "기존 문구", decision: "UNSUITABLE", summary: "근거 부족", improvementNote: null, findings: [] };
    const newReport = { ...oldReport, runId: "run-2", stage: "RA_RECHECK", version: 2, reviewedText: "추천 문구", decision: "SUITABLE" };
    const getReview = vi.fn().mockResolvedValueOnce({ reviewId: "review-1", title: "광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "기존 문구", reviewingText: "추천 문구", createdAt: "2026-12-09", runStatus: "RUNNING", latestRunId: "run-2", report: oldReport, suggestion: null, legal: null, attachments: [] }).mockResolvedValue({ reviewId: "review-1", title: "광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "기존 문구", createdAt: "2026-12-09", runStatus: "SUCCEEDED", latestRunId: "run-2", report: newReport, suggestion: null, legal: null, attachments: [] });
    const getRun = vi.fn().mockResolvedValueOnce({ runId: "run-2", stage: "RA_RECHECK", runStatus: "RUNNING", error: null }).mockResolvedValue({ runId: "run-2", stage: "RA_RECHECK", runStatus: "SUCCEEDED", error: null });
    const provider = new ApiCheckProvider(null, { getReview, getRun } as never);
    expect(await provider.getResult("review-1")).toMatchObject({ status: "ready", data: { reportReady: false, reportVersion: null, copy: "추천 문구", marketingJudgment: undefined } });
    expect(await provider.getResult("review-1")).toMatchObject({ status: "ready", data: { reportReady: true, reportVersion: 2, copy: "추천 문구", marketingJudgment: "approved" } });
  });

  it("shows the screening run's trace when the latest run is an AI suggestion", async () => {
    const report = { runId: "run-1", stage: "AI_SCREENING", version: 1, reviewedText: "광고", decision: "UNSUITABLE", summary: "근거", improvementNote: null, findings: [] };
    const getReview = vi.fn().mockResolvedValue({ reviewId: "review-1", title: "광고", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "광고", createdAt: "2026-12-09", runStatus: "SUCCEEDED", latestRunId: "run-suggest", report, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: [] });
    const getRun = vi.fn((runId: string) => Promise.resolve({ runId, stage: runId === "run-suggest" ? "RA_SUGGEST" : "AI_SCREENING", runStatus: "SUCCEEDED", error: null }));
    const provider = new ApiCheckProvider(null, { getReview, getRun } as never);
    expect(await provider.getResult("review-1")).toMatchObject({ status: "ready", data: { runId: "run-1", reportReady: true, reportVersion: 1 } });
    expect(getRun).toHaveBeenLastCalledWith("run-1");
  });

  it("uses the backend run stage for RA progress", async () => {
    const getReview = vi.fn().mockResolvedValue({
      reviewId: "review-1", title: "광고 검토", productCategory: "GENERAL_FOOD", channel: "SNS", mainIngredients: [], text: "광고 문구", author: null,
      createdAt: "2026-12-01T09:00:00+09:00", runStatus: "RUNNING", latestRunId: "run-ra", report: null, previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: [],
    });
    const getRun = vi.fn().mockResolvedValue({
      reviewId: "review-1", runId: "run-ra", stage: "RA_RECHECK", runStatus: "RUNNING", attempt: 1, updatedAt: "2026-12-01T09:01:00+09:00", startedAt: null, finishedAt: null, error: null,
    });
    const provider = new ApiCheckProvider(null, { getReview, getRun } as never);

    const progress = await provider.getProgress("review-1");

    expect(progress).toMatchObject({ status: "ready", data: { currentStep: "RA_RECHECK", owner: "RA" } });
    if (progress.status === "ready") expect(progress.data.steps.find((step) => step.id === "RA_RECHECK")?.status).toBe("in-progress");
  });

  it("provides an isolated fixture result and progress flow", async () => {
    const provider = new FixtureCheckProvider();
    const result = await provider.getResult("fixture-check-1");
    const progress = await provider.getProgress("fixture-check-1");

    expect(result.status).toBe("ready");
    if (result.status === "ready") {
      expect(result.data.findings.length).toBeGreaterThan(0);
      expect(result.data.reviewId).toBe("fixture-review-1");
    }
    expect(progress.status).toBe("ready");
    if (progress.status === "ready") {
      expect(progress.data.steps.some((step) => step.status === "in-progress")).toBe(true);
    }
  });

  it("uses a review-ready demo copy for the screenshot flow", async () => {
    const result = await new FixtureCheckProvider().getResult("fixture-check-1");

    expect(result).toMatchObject({ status: "ready", data: { title: "저당 에너지바 광고", reviewId: "fixture-review-1" } });
  });

  it("derives an approved fixture result from a compliant submitted copy", async () => {
    const provider = new FixtureCheckProvider();
    await provider.startCheck({ title: "안전 광고", productType: "general-food", ingredient: "원료", channel: "상세페이지", copy: "건강한 생활에 도움을 줄 수 있어요", attachments: [] });
    const result = await provider.getResult("fixture-check-1");

    expect(result).toMatchObject({ status: "ready", data: { marketingJudgment: "approved", findings: [{ severity: "safe" }] } });
  });

  it("returns a marketing judgment and recommendation for the fixture flow", async () => {
    const provider = new FixtureCheckProvider();
    const result = await provider.getResult("fixture-check-1");
    const recommendation = await provider.requestRecommendation("fixture-check-1");

    expect(result).toMatchObject({ status: "ready", data: { marketingJudgment: "rejected" } });
    expect(recommendation).toMatchObject({ status: "ready", data: { selectedRecommendation: "건강한 생활에 도움을 줄 수 있어요" } });
  });

  it("shares a marketing action with the review detail provider", async () => {
    const store = createFixtureWorkflowStore();
    const checkProvider = new FixtureCheckProvider("LG-1", store);
    const reviewProvider = new FixtureProvider("LG-1", undefined, store);
    await checkProvider.performMarketingAction({ checkId: "fixture-check-1", reviewId: "fixture-review-1", action: "request-legal-review" });

    const detail = await reviewProvider.getReviewDetail("fixture-review-1");
    expect(detail).toMatchObject({ status: "ready", data: { status: "legal-pending", canDecide: true } });
  });
});
