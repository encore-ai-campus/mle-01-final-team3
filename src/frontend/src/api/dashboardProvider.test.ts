import { describe, expect, it } from "vitest";
import { ApiProvider } from "./apiProvider";
import type { ReviewFlowApi } from "./reviewFlowApi";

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
    updatedAt: "2026-11-30T10:00:00+09:00", sentAt: null, decidedAt: null, closedAt: null, allowedActions: [],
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

describe("dashboard provider mapping", () => {
  it("maps marketing dashboard metrics, task links, and review detail paths without advertiser", async () => {
    const reviewFlow = { getDashboard: async () => marketingDashboard } as unknown as ReviewFlowApi;
    const result = await new ApiProvider({ reviewFlow }).getDashboard();

    expect(result).toMatchObject({
      status: "ready",
      data: {
        role: "MARKETING",
        metrics: [
          { id: "completed-reviews", label: "이번 달 심의", value: 12 },
          { id: "ra-reviews", label: "이번 달 AI 추천", value: 3 },
          { id: "legal-sent-reviews", label: "이번 달 검토 요청", value: 5 },
        ],
        tasks: [
          { id: "unsuitable-to-act", count: 2, path: "/reviews?aiJudgment=rejected&assignee=ME&action=RUN_RA" },
          { id: "opinion-to-check", count: 1, path: "/reviews?assignee=ME&action=PUBLISH" },
        ],
        recentReports: [{ id: "revw_001", detailPath: "/reviews/revw_001", title: "홍삼 광고" }],
      },
    });
    if (result.status === "ready") expect(result.data).not.toHaveProperty("advertiser");
  });

  it("adds the legal-waiting card first and keeps row details for the recent table", async () => {
    const reviewFlow = { getDashboard: async () => ({ ...marketingDashboard, tasks: { ...marketingDashboard.tasks, legalWaiting: 1 } }) } as unknown as ReviewFlowApi;
    const result = await new ApiProvider({ reviewFlow }).getDashboard();

    expect(result).toMatchObject({
      status: "ready",
      data: {
        tasks: [
          { id: "legal-waiting", label: "검토 요청 대기", count: 1, tone: "info", path: "/reviews?assignee=ME&legalStage=PENDING" },
          { id: "unsuitable-to-act", label: "부적합 처리 필요", tone: "danger" },
          { id: "opinion-to-check", label: "검토 의견 확인", tone: "warning" },
        ],
        recentReports: [{ id: "revw_001", category: "GENERAL_FOOD", version: 1, legalStatus: null }],
      },
    });
  });

  it("maps legal submissions to legal detail paths and legal task links", async () => {
    const reviewFlow = { getDashboard: async () => legalDashboard } as unknown as ReviewFlowApi;
    const result = await new ApiProvider({ reviewFlow }).getDashboard();

    expect(result).toMatchObject({
      status: "ready",
      data: {
        role: "LEGAL",
        metrics: [
          { id: "received-this-month", label: "이번 달 접수", value: 8 },
          { id: "opinion-sent-this-month", label: "이번 달 의견 전송", value: 2 },
        ],
        tasks: [
          { id: "pending", count: 3, path: "/legal-submissions?status=PENDING" },
          { id: "in-review", count: 1, path: "/legal-submissions?status=IN_REVIEW&reviewer=ME" },
          { id: "completed-today", count: 2, path: "/legal-submissions?decidedPeriod=TODAY" },
        ],
        recentReports: [{ id: "sub_001", detailPath: "/legal-submissions/sub_001", title: "홍삼 광고" }],
      },
    });
  });
});
