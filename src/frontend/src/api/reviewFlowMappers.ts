import type { BackendDashboard, BackendDashboardRow, BackendReviewDetail, LegalSubmissionDetail, ReviewListItem, ReviewListResponse, ReviewReport as BackendReviewReport } from "./reviewFlowTypes";
import type { CheckFinding, DashboardMetric, DashboardRecentReport, DashboardSummary, DashboardTask, ReviewDetail, ReviewReport, ReviewStatus, ReviewTask } from "../types/domain";

export function mapBackendDashboardToDomain(dashboard: BackendDashboard): DashboardSummary {
  const metrics: DashboardMetric[] = "completedReviews" in dashboard.summary
    ? [
      { id: "completed-reviews", label: "이번 달 심의", value: dashboard.summary.completedReviews },
      { id: "ra-reviews", label: "이번 달 AI 추천", value: dashboard.summary.raReviews },
      { id: "legal-sent-reviews", label: "이번 달 검토 요청", value: dashboard.summary.legalSentReviews },
    ]
    : [
      { id: "received-this-month", label: "이번 달 접수", value: dashboard.summary.receivedThisMonth },
      { id: "opinion-sent-this-month", label: "이번 달 의견 전송", value: dashboard.summary.opinionSentThisMonth },
    ];
  const tasks: DashboardTask[] = "unsuitableToAct" in dashboard.tasks
    ? [
      ...(dashboard.tasks.legalWaiting === undefined ? [] : [{ id: "legal-waiting", label: "법무 검토 대기", description: "적합 판정을 받아 법무 검토를 기다리는 보고서", tone: "info" as const, count: dashboard.tasks.legalWaiting, path: "/reviews?assignee=ME&legalStage=PENDING" }]),
      { id: "unsuitable-to-act", label: "부적합 수정 필요", description: "부적합 판정을 받아 문구 수정이 필요한 보고서", tone: "danger" as const, count: dashboard.tasks.unsuitableToAct, path: "/reviews?aiJudgment=rejected&assignee=ME&action=RUN_RA" },
      { id: "opinion-to-check", label: "법무 의견 도착", description: "법무팀 의견이 도착해 확인이 필요한 보고서", tone: "warning" as const, count: dashboard.tasks.opinionToCheck, path: "/reviews?assignee=ME&action=PUBLISH" },
    ]
    : [
      { id: "pending", label: "검토 대기", description: "담당자가 정해지지 않은 보고서", tone: "info", count: dashboard.tasks.pending, path: "/legal-submissions?status=PENDING" },
      { id: "in-review", label: "검토 중", description: "내가 맡아 검토 중인 보고서", tone: "warning", count: dashboard.tasks.inReview, path: "/legal-submissions?status=IN_REVIEW&reviewer=ME" },
      { id: "completed-today", label: "오늘 의견 전송", description: "오늘 법무팀이 의견을 보낸 보고서", tone: "success", count: dashboard.tasks.completedToday, path: "/legal-submissions?decidedPeriod=TODAY" },
    ];
  return { role: dashboard.role, asOf: dashboard.asOf, metrics, tasks, recentReports: dashboard.recentReports.map(mapDashboardRecentReport) };
}

function mapDashboardRecentReport(item: BackendDashboardRow): DashboardRecentReport {
  if ("productCategory" in item) {
    return {
      id: item.reviewId,
      title: item.title,
      author: item.author?.name ?? "미지정",
      status: mapListStatus(item),
      judgment: item.decision ? mapJudgment(item.decision) : "pending",
      processedAt: item.decidedAt ?? item.closedAt,
      submittedAt: item.sentAt ?? item.createdAt,
      detailPath: `/reviews/${encodeURIComponent(item.reviewId)}`,
      category: item.productCategory,
      version: item.version,
      legalStatus: item.legalStatus,
    };
  }
  return {
    id: item.submissionId,
    title: item.title ?? item.reviewId,
    author: item.reviewer?.name ?? "미지정",
    status: mapLegalSubmissionStatus(item.legalStatus),
    judgment: mapJudgment(item.decision),
    processedAt: item.decidedAt,
    submittedAt: item.sentAt,
    detailPath: `/legal-submissions/${encodeURIComponent(item.submissionId)}`,
  };
}

function mapLegalSubmissionStatus(status: "PENDING" | "IN_REVIEW" | "OPINION_SENT"): ReviewStatus {
  if (status === "PENDING") return "legal-pending";
  if (status === "IN_REVIEW") return "legal-in-progress";
  return "legal-opinion-sent";
}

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
    attachments: (detail.attachments ?? []).map((item) => item.filename),
    attachmentFiles: (detail.attachments ?? []).map((item) => ({ id: item.attachmentId, name: item.filename, size: item.size })),
    findings: detail.report ? detail.report.findings.map(mapReviewFindingToDomain) : [],
    evidencePath: [],
    canDecide: detail.allowedActions.length > 0,
    readOnlyReason: detail.allowedActions.length > 0 ? null : "현재 상태에서 처리할 수 있는 작업이 없습니다.",
    decisionReason: detail.report?.summary ?? null,
    legalOpinion: detail.legal?.reason ?? null,
    pdfUrl: `/reviews/${encodeURIComponent(detail.reviewId)}/report.pdf`,
    report,
    channel: detail.channel,
    recognitionNo: detail.recognitionNo ?? null,
    netWeight: detail.netWeight ?? null,
    shelfLife: detail.shelfLife ?? null,
    mainIngredients: detail.mainIngredients,
    runStatus: detail.runStatus,
    latestRunId: detail.latestRunId,
    suggestion: detail.suggestion,
    suggestionHistory: detail.suggestionHistory ?? [],
    additionalProductInfo: detail.additionalProductInfo ?? {},
    legal: detail.legal,
    allowedActions: detail.allowedActions,
    backendReport: detail.report,
    previousBackendReport: detail.previousReport,
    closeType: detail.closeType,
  };
}

export function mapLegalSubmissionDetailToDomain(detail: LegalSubmissionDetail): ReviewDetail {
  const mapped = mapReviewDetailToDomain({
    reviewId: detail.reviewId,
    recognitionNo: detail.recognitionNo ?? null,
    netWeight: detail.netWeight ?? null,
    shelfLife: detail.shelfLife ?? null,
    title: detail.title,
    productCategory: detail.productCategory,
    channel: detail.channel,
    mainIngredients: detail.mainIngredients,
    text: detail.text,
    attachments: detail.attachments,
    author: detail.sender,
    createdAt: detail.sentAt,
    runStatus: "SUCCEEDED",
    latestRunId: detail.reportRunId,
    report: detail.report,
    previousReport: detail.previousReport ?? null,
    suggestion: null,
    legal: {
      submissionId: detail.submissionId,
      legalStatus: detail.legalStatus,
      reviewer: detail.reviewer,
      sentAt: detail.sentAt,
      startedAt: detail.startedAt,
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
    closeType: item.closeType,
    latestRunId: item.latestRunId,
    reportRunId: item.reportRunId,
    submissionId: item.submissionId,
    allowedActions: item.allowedActions,
  };
}

function mapReport(report: BackendReviewReport): ReviewReport {
  return {
    stage: report.stage === "RA_RECHECK" ? "second-review" : "first-review",
    title: "현재 검토 보고서",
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
    findings: report.findings.map(mapReviewFindingToDomain),
  };
}

export function mapReviewFindingToDomain(finding: BackendReviewReport["findings"][number]): CheckFinding {
  return {
    id: finding.sentenceId,
    severity: finding.decision === "UNSUITABLE" ? "violation-suspected" : "safe",
    phrase: finding.text,
    reason: finding.rationale,
    allowedCopy: finding.alternativeText,
    alternatives: finding.alternativeText ? [finding.alternativeText] : [],
    violationCode: finding.violationCode,
    alternativeText: finding.alternativeText,
    evidence: finding.sources.map(({ title, reference, url, ...metadata }) => ({
      label: title,
      source: reference,
      href: url,
      ...metadata,
    })),
    referenceCases: finding.referenceCases,
    evidencePaths: finding.evidencePaths ?? [],
    candidateAudit: finding.candidateAudit ?? null,
  };
}

function mapDetailStatus(detail: BackendReviewDetail): ReviewStatus {
  if (detail.closeType === "CANCELED") return "marketing-cancelled";
  if (detail.legal?.legalStatus === "PENDING") return "legal-pending";
  if (detail.legal?.legalStatus === "IN_REVIEW") return "legal-in-progress";
  if (detail.legal?.legalStatus === "OPINION_SENT") return "legal-opinion-sent";
  if (detail.runStatus === "RUNNING" || detail.runStatus === "QUEUED") return "in-progress";
  if (detail.report?.decision === "SUITABLE") return "marketing-completed-approved";
  if (detail.report?.decision === "UNSUITABLE") return "marketing-completed-rejected";
  return "waiting";
}

function mapListStatus(item: ReviewListItem): ReviewStatus {
  if (item.result === "PUBLISHED" || item.result === "ENDED") return "completed";
  if (item.result === "CANCELED") return "marketing-cancelled";
  if (item.legalStatus === "PENDING") return "legal-pending";
  if (item.legalStatus === "IN_REVIEW") return "legal-in-progress";
  if (item.legalStatus === "OPINION_SENT" || item.result === "LEGAL_OPINION_SENT") return "legal-opinion-sent";
  if (item.runStatus === "RUNNING" || item.runStatus === "QUEUED") return "in-progress";
  if (item.decision === "SUITABLE") return "marketing-completed-approved";
  if (item.decision === "UNSUITABLE") return "marketing-completed-rejected";
  return "waiting";
}

function mapJudgment(decision: "SUITABLE" | "UNSUITABLE" | null): "approved" | "rejected" | "pending" {
  if (decision === null) return "pending";
  return decision === "SUITABLE" ? "approved" : "rejected";
}
