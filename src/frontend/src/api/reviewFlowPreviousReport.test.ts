import { describe, expect, it } from "vitest";
import { parseBackendReviewDetail } from "./reviewFlowTypes";

const previous = {
  runId: "run_2", stage: "RA_RECHECK", version: 2, reviewedText: "2차 문구",
  decision: "UNSUITABLE", summary: "표현 근거 부족", improvementNote: "문구 수정",
  findings: [], legalCheckFlags: [],
};

const detail = {
  reviewId: "review_1", title: "광고", productCategory: "GENERAL_FOOD", channel: "SNS",
  mainIngredients: [], text: "1차 문구", author: null, createdAt: "2026-12-08T10:00:00+09:00",
  runStatus: "SUCCEEDED", latestRunId: "run_3", report: { ...previous, runId: "run_3", version: 3 },
  previousReport: previous, suggestion: null, legal: null, closeType: null, closedAt: null,
  allowedActions: [],
};

describe("previous review report response", () => {
  it("parses a full preceding report with its findings", () => {
    expect(parseBackendReviewDetail(detail).previousReport).toEqual(previous);
  });

  it("accepts the earlier summary response during backend rollout", () => {
    const summary = { version: 2, decision: "UNSUITABLE", reviewedText: "2차 문구" };
    expect(parseBackendReviewDetail({ ...detail, previousReport: summary }).previousReport).toEqual(summary);
  });
});
