import { describe, expect, it, vi } from "vitest";
import { RestClient } from "./restClient";
import { RestReviewFlowApi } from "./reviewFlowApi";

const marketingDashboard = {
  role: "MARKETING",
  asOf: "2026-11-30T12:00:00+09:00",
  summary: { completedReviews: 12, raReviews: 3, legalSentReviews: 5 },
  tasks: { unsuitableToAct: 2, opinionToCheck: 1, suggestionToCheck: 4 },
  recentReports: [{
    reviewId: "revw_001", title: "홍삼 광고", version: 1, productCategory: "GENERAL_FOOD",
    author: { userId: "usr_001", name: "마케팅 담당자" }, stage: "AI_SCREENING", decision: "SUITABLE",
    result: "SUITABLE", runStatus: "SUCCEEDED", latestRunId: "run_001", reportRunId: "run_001",
    legalStatus: null, submissionId: null, closeType: null, createdAt: "2026-11-30T10:00:00+09:00",
    updatedAt: "2026-11-30T10:00:00+09:00", sentAt: null, decidedAt: null, closedAt: null,
    allowedActions: [], advertiser: "무시할 레거시 필드",
  }],
} as const;

const legalDashboard = {
  role: "LEGAL",
  asOf: "2026-11-30T12:00:00+09:00",
  summary: { receivedThisMonth: 8, opinionSentThisMonth: 2 },
  tasks: { pending: 3, inReview: 1, completedToday: 2 },
  recentReports: [{
    submissionId: "sub_001", reviewId: "revw_001", title: "홍삼 광고", reportRunId: "run_001",
    stage: "AI_SCREENING", decision: "SUITABLE", legalStatus: "PENDING", reviewer: null,
    sentAt: "2026-11-30T10:00:00+09:00", decidedAt: null, allowedActions: ["START_LEGAL_REVIEW"],
  }],
} as const;

const legalDashboardWithoutReport = {
  ...legalDashboard,
  recentReports: [{ ...legalDashboard.recentReports[0], reportRunId: null, stage: null, decision: null }],
} as const;

describe("backend dashboard contract", () => {
  it.each([
    ["MARKETING", marketingDashboard],
    ["LEGAL", legalDashboard],
    ["ADMIN", { ...legalDashboard, role: "ADMIN" }],
  ])("parses the role-based dashboard response for %s", async (_role, payload) => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } }),
    );
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    const dashboard = await (api as RestReviewFlowApi & { getDashboard(): Promise<typeof payload> }).getDashboard();

    expect(fetchImpl).toHaveBeenCalledWith("http://localhost:8000/api/v1/dashboard?recentLimit=10", expect.objectContaining({ credentials: "include" }));
    expect(dashboard.role).toBe(payload.role);
    expect(dashboard.asOf).toBe(payload.asOf);
    expect(dashboard.summary).toEqual(payload.summary);
    expect(dashboard.tasks).toEqual(payload.tasks);
    expect(dashboard.recentReports).toHaveLength(payload.recentReports.length);
    expect(dashboard.recentReports[0]).not.toHaveProperty("advertiser");
    expect(dashboard.recentReports[0]).not.toHaveProperty("sendToLegal");
  });

  it("accepts a legal row whose report is not available yet", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify(legalDashboardWithoutReport), { status: 200, headers: { "Content-Type": "application/json" } }),
    );
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await expect(api.getDashboard()).resolves.toMatchObject({
      role: "LEGAL",
      recentReports: [{ reportRunId: null, stage: null, decision: null }],
    });
  });

  it("rejects a role with the other department's dashboard shape", async () => {
    const payload = { ...marketingDashboard, role: "LEGAL" };
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } }),
    );
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await expect(api.getDashboard()).rejects.toMatchObject({ kind: "invalid-payload" });
  });
});
