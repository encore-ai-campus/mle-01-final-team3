import type { BackendReviewDetail, LegalSubmissionDetail, ReviewListItem, ReviewListResponse, ReviewReport as BackendReviewReport } from "./reviewFlowTypes";
import type { CheckFinding, ReviewDetail, ReviewReport, ReviewStatus, ReviewTask } from "../types/domain";

export function mapReviewListResponseToTasks(response: ReviewListResponse): ReviewTask[] {
  const tasks = response.items.map(mapReviewListItem);
  Object.defineProperty(tasks, "nextCursor", { value: response.nextCursor, enumerable: false, configurable: true });
  return tasks;
}

export function mapReviewDetailToDomain(detail: BackendReviewDetail): ReviewDetail {
  const report = detail.report ? mapReport(detail.report) : undefined;
  return {
    id: detail.reviewId,
    title: detail.title,
    advertiser: "미지정",
    author: detail.author?.name ?? "미지정",
    category: detail.productCategory,
    submittedAt: detail.createdAt,
    sentAt: detail.legal?.sentAt ?? detail.createdAt,
    status: mapDetailStatus(detail),
    judgment: detail.report ? mapJudgment(detail.report.decision) : "pending",
    assignee: detail.legal?.reviewer?.name ?? null,
    processedAt: detail.legal?.decidedAt ?? detail.closedAt,
    ownerId: detail.author?.userId ?? null,
    copy: detail.text,
    attachments: [],
    findings: detail.report ? detail.report.findings.map(mapFinding) : [],
    evidencePath: [],
    canDecide: detail.allowedActions.length > 0,
    readOnlyReason: detail.allowedActions.length > 0 ? null : "현재 상태에서 처리할 수 있는 작업이 없습니다.",
    decisionReason: detail.report?.summary ?? null,
    legalOpinion: detail.legal?.reason ?? null,
    pdfUrl: `/reviews/${encodeURIComponent(detail.reviewId)}/report.pdf`,
    report,
    channel: detail.channel,
    mainIngredients: detail.mainIngredients,
    runStatus: detail.runStatus,
    latestRunId: detail.latestRunId,
    suggestion: detail.suggestion,
    legal: detail.legal,
    allowedActions: detail.allowedActions,
    backendReport: detail.report,
  };
}

export function mapLegalSubmissionDetailToDomain(detail: LegalSubmissionDetail): ReviewDetail {
  const mapped = mapReviewDetailToDomain({
    reviewId: detail.reviewId,
    title: detail.title,
    productCategory: detail.productCategory,
    channel: detail.channel,
    mainIngredients: detail.mainIngredients,
    text: detail.text,
    author: detail.sender,
    createdAt: detail.sentAt,
    runStatus: "SUCCEEDED",
    latestRunId: detail.reportRunId,
    report: detail.report,
    previousReport: null,
    suggestion: null,
    legal: {
      submissionId: detail.submissionId,
      legalStatus: detail.legalStatus,
      reviewer: detail.reviewer,
      sentAt: detail.sentAt,
      decidedAt: detail.decidedAt,
      reason: detail.reason,
    },
    closeType: null,
    closedAt: null,
    allowedActions: detail.allowedActions,
  });
  return { ...mapped, id: detail.submissionId, allowedActions: detail.allowedActions };
}

function mapReviewListItem(item: ReviewListItem): ReviewTask {
  return {
    id: item.reviewId,
    title: item.title,
    advertiser: "미지정",
    author: item.author?.name ?? "미지정",
    category: item.productCategory,
    submittedAt: item.createdAt,
    sentAt: item.sentAt ?? item.createdAt,
    status: mapListStatus(item),
    judgment: item.decision ? mapJudgment(item.decision) : "pending",
    assignee: item.author?.name ?? null,
    processedAt: item.decidedAt ?? item.closedAt,
    ownerId: item.author?.userId ?? null,
    version: item.version,
    stage: item.stage,
    legalStatus: item.legalStatus,
    latestRunId: item.latestRunId,
    reportRunId: item.reportRunId,
    allowedActions: item.allowedActions,
  };
}

function mapReport(report: BackendReviewReport): ReviewReport {
  return {
    stage: report.stage === "RA_RECHECK" ? "second-review" : "first-review",
    title: `${report.version}차 심의 보고서`,
    summary: report.summary,
    sections: [
      { label: "심의 차수", value: `${report.version}차 심의` },
      { label: "검토 결과", value: report.decision === "SUITABLE" ? "적합" : "부적합" },
      { label: "검토 문구", value: report.reviewedText },
      ...(report.improvementNote ? [{ label: "개선 안내", value: report.improvementNote }] : []),
    ],
    references: [],
    version: report.version,
    decision: report.decision,
    reviewedText: report.reviewedText,
    improvementNote: report.improvementNote,
    findings: report.findings.map(mapFinding),
  };
}

function mapFinding(finding: BackendReviewReport["findings"][number]): CheckFinding {
  return {
    id: finding.sentenceId,
    severity: finding.decision === "UNSUITABLE" ? "violation-suspected" : "safe",
    phrase: finding.text,
    reason: finding.rationale,
    allowedCopy: finding.alternativeText,
    alternatives: finding.alternativeText ? [finding.alternativeText] : [],
    violationCode: finding.violationCode,
    alternativeText: finding.alternativeText,
    evidence: finding.sources.map((source) => ({ label: source.title, source: source.reference, href: source.url, lawText: source.lawText, noticeNo: source.noticeNo, effectiveDate: source.effectiveDate })),
    referenceCases: finding.referenceCases,
  };
}

function mapDetailStatus(detail: BackendReviewDetail): ReviewStatus {
  if (detail.legal?.legalStatus === "PENDING") return "legal-pending";
  if (detail.legal?.legalStatus === "IN_REVIEW") return "legal-in-progress";
  if (detail.legal?.legalStatus === "OPINION_SENT") return "legal-review";
  if (detail.runStatus === "RUNNING" || detail.runStatus === "QUEUED") return "in-progress";
  if (detail.report?.decision === "SUITABLE") return "marketing-completed-approved";
  if (detail.report?.decision === "UNSUITABLE") return "marketing-completed-rejected";
  return "waiting";
}

function mapListStatus(item: ReviewListItem): ReviewStatus {
  if (item.legalStatus === "PENDING") return "legal-pending";
  if (item.legalStatus === "IN_REVIEW") return "legal-in-progress";
  if (item.legalStatus === "OPINION_SENT") return "legal-review";
  if (item.runStatus === "RUNNING" || item.runStatus === "QUEUED") return "in-progress";
  if (item.result === "PUBLISHED" || item.result === "ENDED" || item.result === "CANCELED") return "completed";
  if (item.decision === "SUITABLE") return "marketing-completed-approved";
  if (item.decision === "UNSUITABLE") return "marketing-completed-rejected";
  return "waiting";
}

function mapJudgment(decision: "SUITABLE" | "UNSUITABLE"): "approved" | "rejected" {
  return decision === "SUITABLE" ? "approved" : "rejected";
}
