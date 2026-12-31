import { ContractApiClient } from "./client";
import { createApiError, toApiError, type ApiError } from "./errors";
import { mapBackendDashboardToDomain, mapLegalSubmissionDetailToDomain, mapReviewDetailToDomain, mapReviewListResponseToTasks } from "./reviewFlowMappers";
import type { RestClient } from "./restClient";
import type { ReviewFlowApi } from "./reviewFlowApi";
import type { NotificationListResponse } from "./reviewFlowTypes";
import type { ApiProviderOptions, DataProvider, ReviewQuery } from "../types/api";
import type {
  Account,
  CheckFinding,
  DashboardSummary,
  DataState,
  DecisionInput,
  Employee,
  EmployeeDeleteResult,
  EmployeeInput,
  NotificationFeed,
  PasswordUpdateInput,
  PasswordUpdateResult,
  ReviewDetail,
  ReviewReport,
  ReviewReportStage,
  ReviewTask,
  ReviewUpdateInput,
  ReviewWorkflowActionInput,
} from "../types/domain";

const notConfiguredMessage = "검증된 API 연결이 설정되지 않았습니다.";

export class ApiProvider implements DataProvider {
  private readonly client: ContractApiClient | null;
  private readonly restClient: RestClient | null;
  private readonly authApi: ApiProviderOptions["authApi"];
  public readonly reviewFlow: NonNullable<ApiProviderOptions["reviewFlow"]> | undefined;
  public readonly adminUsers: NonNullable<ApiProviderOptions["adminUsers"]> | undefined;
  public readonly library: NonNullable<ApiProviderOptions["library"]> | undefined;

  public constructor(options: ApiProviderOptions = {}) {
    this.client = options.contract ? new ContractApiClient(options.contract) : null;
    this.restClient = options.restClient ?? null;
    this.reviewFlow = options.reviewFlow ?? undefined;
    this.adminUsers = options.adminUsers ?? undefined;
    this.library = options.library ?? undefined;
    this.authApi = options.authApi ?? null;
  }

  public getDashboard(): Promise<DataState<DashboardSummary>> {
    if (this.reviewFlow) {
      return this.run("getDashboard", () => this.reviewFlow?.getDashboard(), mapBackendDashboardToDomain, true);
    }
    return this.run("getDashboard", () => this.client?.getDashboard(), parseDashboard);
  }

  public listReviews(query: ReviewQuery): Promise<DataState<ReviewTask[]>> {
    if (this.reviewFlow) {
      return this.run("listReviews", () => this.reviewFlow?.listReviews(toReviewFlowQuery(query)), mapReviewListResponseToTasks, true);
    }
    return this.run("listReviews", () => this.client?.listReviews(query), parseReviewList);
  }

  public getReviewDetail(reviewId: string): Promise<DataState<ReviewDetail>> {
    if (this.reviewFlow) {
      return this.run("getReviewDetail", () => this.reviewFlow?.getReview(reviewId), mapReviewDetailToDomain, true);
    }
    return this.run(
      "getReviewDetail",
      () => this.client?.getReviewDetail(reviewId),
      parseReviewDetail,
    );
  }

  public submitDecision(input: DecisionInput): Promise<DataState<ReviewDetail>> {
    return this.run(
      "submitDecision",
      () => this.client?.submitDecision(input),
      parseReviewDetail,
    );
  }

  public getAccount(): Promise<DataState<Account>> {
    if (this.authApi) return this.run("getAccount", () => this.authApi?.me(), parseAccount, true);
    return this.run("getAccount", () => this.client?.getAccount(), parseAccount);
  }

  public updatePassword(
    input: PasswordUpdateInput,
  ): Promise<DataState<PasswordUpdateResult>> {
    if (this.authApi) {
      return this.run(
        "updatePassword",
        async () => ({ account: await this.authApi?.changePassword(input), message: "비밀번호가 변경되었습니다." }),
        parsePasswordUpdateResult,
        true,
      );
    }
    return this.run(
      "updatePassword",
      () => this.client?.updatePassword(input),
      parsePasswordUpdateResult,
    );
  }

  public listNotifications(recentOnly = false): Promise<DataState<NotificationFeed>> {
    if (this.reviewFlow) {
      const reviewFlow = this.reviewFlow;
      return this.run("listNotifications", () => recentOnly ? loadRecentNotifications(reviewFlow) : reviewFlow.listNotifications(), mapBackendNotifications, true);
    }
    return this.run(
      "listNotifications",
      () => this.client?.listNotifications(),
      parseNotificationFeed,
    );
  }

  public markNotificationsRead(recentOnly = false): Promise<DataState<NotificationFeed>> {
    if (this.reviewFlow) {
      const reviewFlow = this.reviewFlow;
      return this.run("markNotificationsRead", async () => {
        await reviewFlow.markNotificationsRead();
        return recentOnly ? loadRecentNotifications(reviewFlow) : reviewFlow.listNotifications();
      }, mapBackendNotifications, true);
    }
    return this.run(
      "markNotificationsRead",
      () => this.client?.markNotificationsRead(),
      parseNotificationFeed,
    );
  }

  public clearNotifications(): Promise<DataState<NotificationFeed>> {
    const reviewFlow = this.reviewFlow;
    if (!reviewFlow) return Promise.resolve({ status: "not-configured", message: "알림을 비울 수 없습니다." });
    return this.run("clearNotifications", async () => {
      await reviewFlow.clearNotifications();
      return { items: [], nextCursor: null };
    }, mapBackendNotifications, true);
  }

  public listEmployees(search?: string): Promise<DataState<Employee[]>> { return this.run("listEmployees", () => this.client?.listEmployees(search), parseEmployeeList); }
  public getEmployee(employeeId: string): Promise<DataState<Employee>> { return this.run("getEmployee", () => this.client?.getEmployee(employeeId), parseEmployee); }
  public createEmployee(input: EmployeeInput): Promise<DataState<Employee>> { return this.run("createEmployee", () => this.client?.createEmployee(input), parseEmployee); }
  public updateEmployee(employeeId: string, input: EmployeeInput): Promise<DataState<Employee>> { return this.run("updateEmployee", () => this.client?.updateEmployee(employeeId, input), parseEmployee); }
  public deleteEmployee(employeeId: string): Promise<DataState<EmployeeDeleteResult>> { return this.run("deleteEmployee", () => this.client?.deleteEmployee(employeeId), parseEmployeeDeleteResult); }
  public async getReviewReport(reviewId: string, stage: ReviewReportStage): Promise<DataState<ReviewReport>> {
    if (this.reviewFlow) {
      const detail = await this.getReviewDetail(reviewId);
      if (detail.status !== "ready") return detail;
      const report = detail.data.report;
      if (!report || (stage === "first-review" && report.stage !== "first-review") || (stage === "second-review" && report.stage !== "second-review") || stage === "legal" || stage === "legal-review") {
        return { status: "empty", message: "요청한 단계의 보고서가 없습니다." };
      }
      return { status: "ready", data: report };
    }
    return this.run("getReviewReport", () => this.client?.getReviewReport(reviewId, stage), parseReviewReport);
  }
  public updateReview(reviewId: string, input: ReviewUpdateInput): Promise<DataState<ReviewTask>> { return this.run("updateReview", () => this.client?.updateReview(reviewId, input), parseReviewTask); }
  public performReviewAction(input: ReviewWorkflowActionInput): Promise<DataState<ReviewDetail>> {
    if (this.reviewFlow && input.action === "start-legal-review") {
      return this.run("performReviewAction", async () => {
        await this.reviewFlow!.startLegalReview(input.reviewId);
        return this.reviewFlow!.getLegalSubmission(input.reviewId);
      }, mapLegalSubmissionDetailToDomain, true);
    }
    return this.run("performReviewAction", () => this.client?.performReviewAction(input), parseReviewDetail);
  }

  private async run<T, P = unknown>(
    operation: string,
    request: () => Promise<P> | undefined,
    parse: (payload: P) => T,
    configured = this.client !== null,
  ): Promise<DataState<T>> {
    if (!configured) {
      return { status: "not-configured", message: `${operation}: ${notConfiguredMessage}` };
    }

    try {
      const payload = await request();
      if (payload === undefined) return { status: "not-configured", message: `${operation}: ${notConfiguredMessage}` };
      return { status: "ready", data: parse(payload as P) };
    } catch (error) {
      if (error instanceof Error && error.message.startsWith("검증된 API 작업")) {
        return { status: "not-configured", message: error.message };
      }

      const apiError = isApiError(error) ? error : toApiError(error);
      return { status: "error", error: apiError };
    }
  }
}

function toReviewFlowQuery(query: ReviewQuery): import("./reviewFlowTypes").ReviewListQuery {
  const processingStatus = query.processingStatus;
  const mappedLegalStatus = processingStatus === "legal-pending" ? "PENDING" : processingStatus === "legal-in-progress" ? "IN_REVIEW" : processingStatus?.startsWith("legal-completed") ? "OPINION_SENT" : undefined;
  const mappedResult = query.result ?? (processingStatus === "marketing-completed-approved" ? "SUITABLE" : processingStatus === "marketing-completed-rejected" ? "UNSUITABLE" : processingStatus === "marketing-cancelled" ? "CANCELED" : undefined);
  return {
    view: query.view,
    q: query.search,
    decision: query.aiJudgment === "approved" ? "SUITABLE" : query.aiJudgment === "rejected" ? "UNSUITABLE" : undefined,
    legalStatus: mappedLegalStatus,
    author: query.assignee,
    cursor: query.cursor,
    limit: query.limit,
    productCategory: query.productCategory,
    stage: query.stage,
    result: mappedResult,
    action: query.action,
  };
}

function parseDashboard(payload: unknown): DashboardSummary {
  if (!isRecord(payload) || !isNumber(payload.pendingCount) || !isNumber(payload.inProgressCount) || !isNumber(payload.completedTodayCount) || !Array.isArray(payload.tasks) || !Array.isArray(payload.recentReports)) {
    throw createApiError("invalid-payload", "대시보드 응답 형식이 올바르지 않습니다.", payload);
  }

  const tasks = parseReviewArray(payload.tasks);
  const recentReports = parseReviewArray(payload.recentReports);
  return {
    role: "ADMIN",
    asOf: new Date().toISOString(),
    metrics: [
      { id: "pending-count", label: "검토 대기", value: payload.pendingCount },
      { id: "in-progress-count", label: "검토 중", value: payload.inProgressCount },
      { id: "completed-today-count", label: "오늘 처리 완료", value: payload.completedTodayCount },
    ],
    tasks: tasks.map((task) => ({ id: task.id, label: task.title, count: 1, path: `/reviews/${encodeURIComponent(task.id)}` })),
    recentReports: recentReports.map((report) => ({
      id: report.id,
      title: report.title,
      author: report.author,
      status: report.status,
      judgment: report.judgment,
      processedAt: report.processedAt,
      detailPath: `/reviews/${encodeURIComponent(report.id)}`,
    })),
  };
}

function parseReviewList(payload: unknown): ReviewTask[] {
  if (!Array.isArray(payload)) {
    throw createApiError("invalid-payload", "검토 목록 응답 형식이 올바르지 않습니다.", payload);
  }

  return parseReviewArray(payload);
}

function parseReviewDetail(payload: unknown): ReviewDetail {
  if (!isRecord(payload) || !isString(payload.copy) || !Array.isArray(payload.attachments) || !isBoolean(payload.canDecide) || !isStringOrNull(payload.readOnlyReason) || !isStringOrNull(payload.decisionReason) || !isStringOrNull(payload.pdfUrl) || (payload.legalOpinion !== undefined && !isStringOrNull(payload.legalOpinion))) {
    throw createApiError("invalid-payload", "검토 상세 응답 형식이 올바르지 않습니다.", payload);
  }

  const task = parseReviewTask(payload);
  if (!payload.attachments.every(isString)) {
    throw createApiError("invalid-payload", "첨부파일 응답 형식이 올바르지 않습니다.", payload.attachments);
  }

  return {
    ...task,
    copy: payload.copy,
    attachments: payload.attachments,
    findings: payload.findings === undefined ? [] : parseCheckFindings(payload.findings),
    evidencePath: payload.evidencePath === undefined ? [] : parseStringArray(payload.evidencePath, "근거 경로"),
    canDecide: payload.canDecide,
    readOnlyReason: payload.readOnlyReason,
    decisionReason: payload.decisionReason,
    legalOpinion: payload.legalOpinion === undefined ? null : payload.legalOpinion,
    pdfUrl: payload.pdfUrl,
    report: payload.report === undefined ? undefined : parseReviewReport(payload.report),
  };
}

function parseReviewReport(payload: unknown): ReviewReport {
  if (!isRecord(payload) || !isReviewReportStage(payload.stage) || !isString(payload.title) || !isString(payload.summary) || !Array.isArray(payload.sections) || !Array.isArray(payload.references)) {
    throw createApiError("invalid-payload", "검토 보고서 응답 형식이 올바르지 않습니다.", payload);
  }
  const sections = payload.sections.map((item) => {
    if (!isRecord(item) || !isString(item.label) || !isString(item.value)) throw createApiError("invalid-payload", "검토 보고서 항목 형식이 올바르지 않습니다.", item);
    return { label: item.label, value: item.value };
  });
  const references = payload.references.map((item) => {
    if (!isRecord(item) || !isString(item.id) || !isString(item.label) || !isReviewReportStage(item.stage)) throw createApiError("invalid-payload", "참조 문서 형식이 올바르지 않습니다.", item);
    return { id: item.id, label: item.label, stage: item.stage };
  });
  return { stage: payload.stage, title: payload.title, summary: payload.summary, sections, references };
}

function parseCheckFindings(payload: unknown): CheckFinding[] {
  if (!Array.isArray(payload)) {
    throw createApiError("invalid-payload", "검토 근거 응답 형식이 올바르지 않습니다.", payload);
  }

  return payload.map((item) => {
    if (!isRecord(item) || !isString(item.id) || !isCheckFindingSeverity(item.severity) || !isString(item.phrase) || !isString(item.reason) || !isStringOrNull(item.allowedCopy) || !Array.isArray(item.evidence) || !Array.isArray(item.alternatives) || !item.alternatives.every(isString)) {
      throw createApiError("invalid-payload", "검토 근거 항목 형식이 올바르지 않습니다.", item);
    }

    const evidence = item.evidence.map((reference) => {
      if (!isRecord(reference) || !isString(reference.label) || !isString(reference.source) || !isStringOrNull(reference.href)) {
        throw createApiError("invalid-payload", "검토 근거 출처 형식이 올바르지 않습니다.", reference);
      }
      return { label: reference.label, source: reference.source, href: reference.href };
    });

    return { id: item.id, severity: item.severity, phrase: item.phrase, reason: item.reason, allowedCopy: item.allowedCopy, evidence, alternatives: item.alternatives };
  });
}

function parseStringArray(payload: unknown, label: string): string[] {
  if (!Array.isArray(payload) || !payload.every(isString)) {
    throw createApiError("invalid-payload", `${label} 응답 형식이 올바르지 않습니다.`, payload);
  }
  return payload;
}

function parseAccount(payload: unknown): Account {
  if (!isRecord(payload) || !isString(payload.userId) || !isString(payload.name) || !isString(payload.email) || !isDepartment(payload.department) || !isUserRole(payload.role) || !isBoolean(payload.needsPasswordChange)) {
    throw createApiError("invalid-payload", "계정 응답 형식이 올바르지 않습니다.", payload);
  }

  return {
    userId: payload.userId,
    name: payload.name,
    email: payload.email,
    department: payload.department,
    role: payload.role,
    needsPasswordChange: payload.needsPasswordChange,
  };
}

function parsePasswordUpdateResult(payload: unknown): PasswordUpdateResult {
  if (!isRecord(payload) || !isString(payload.message)) {
    throw createApiError("invalid-payload", "비밀번호 변경 응답 형식이 올바르지 않습니다.", payload);
  }

  return { account: parseAccount(payload.account), message: payload.message };
}

function parseNotificationFeed(payload: unknown): NotificationFeed {
  if (!isRecord(payload) || !Array.isArray(payload.notifications)) {
    throw createApiError("invalid-payload", "알림 응답 형식이 올바르지 않습니다.", payload);
  }

  const notifications = payload.notifications.map((item) => {
    if (!isRecord(item) || !isString(item.id) || !isString(item.title) || !isString(item.message) || !isString(item.createdAt) || !isBoolean(item.read)) {
      throw createApiError("invalid-payload", "알림 항목 형식이 올바르지 않습니다.", item);
    }

    return {
      id: item.id,
      title: item.title,
      message: item.message,
      createdAt: item.createdAt,
      read: item.read,
    };
  });

  return { notifications };
}

async function loadRecentNotifications(reviewFlow: ReviewFlowApi): Promise<NotificationListResponse> {
  const cutoff = Date.now() - 7 * 24 * 60 * 60 * 1000;
  const items: NotificationListResponse["items"] = [];
  const seen = new Set<string>();
  let cursor: string | undefined;
  while (true) {
    const page = await reviewFlow.listNotifications(cursor ? { cursor } : undefined);
    for (const item of page.items) {
      if (Date.parse(item.createdAt) < cutoff) return { items, nextCursor: null };
      items.push(item);
    }
    if (!page.nextCursor) return { items, nextCursor: null };
    if (seen.has(page.nextCursor)) throw new Error("알림 페이지 조회가 반복됐습니다.");
    seen.add(page.nextCursor);
    cursor = page.nextCursor;
  }
}

function mapBackendNotifications(payload: NotificationListResponse): NotificationFeed {
  const titles: Record<string, string> = {
    SUBMISSION_RECEIVED: "검토 요청 접수",
    LEGAL_OPINION_SENT: "검토 의견",
    RA_SUGGESTED: "추천 문구",
    RA_COMPLETED: "심의 완료",
    LEGAL_REASSIGN_NEEDED: "법무 담당자 재지정 필요",
    RUN_RETRIED: "검토 재시도",
    REVIEW_CLOSED: "검토 종료",
    WORK_HANDED_OVER: "담당 건 이관",
    PASSWORD_CHANGE_REQUIRED: "비밀번호 변경 필요",
    RULE_DRAFT_READY: "사내 규칙 초안",
  };
  return { notifications: payload.items.map((item) => ({
    id: item.notificationId,
    type: item.type,
    title: titles[item.type] ?? item.type,
    message: item.message,
    createdAt: item.createdAt,
    read: item.readAt !== null,
    targetPath: item.target ? `${["SUBMISSION_RECEIVED", "LEGAL_REASSIGN_NEEDED", "RULE_DRAFT_READY"].includes(item.type) ? "/legal-submissions" : "/reviews"}/${encodeURIComponent(item.target)}` : null,
  })) };
}

function parseReviewArray(payload: unknown[]): ReviewTask[] {
  return payload.map(parseReviewTask);
}

function parseReviewTask(payload: unknown): ReviewTask {
  const title = isRecord(payload) && isString(payload.title) ? payload.title : isRecord(payload) && isString(payload.adName) ? payload.adName : null;
  const sentAt = isRecord(payload) && isString(payload.sentAt) ? payload.sentAt : isRecord(payload) && isString(payload.submittedAt) ? payload.submittedAt : null;
  if (!isRecord(payload) || !isString(payload.id) || !title || !sentAt || !isReviewStatus(payload.status) || !isReviewJudgment(payload.judgment) || !isStringOrNull(payload.assignee) || !isStringOrNull(payload.processedAt) || !isStringOrNull(payload.ownerId)) {
    throw createApiError("invalid-payload", "검토 항목 응답 형식이 올바르지 않습니다.", payload);
  }

  return {
    id: payload.id,
    title,
    advertiser: isString(payload.advertiser) ? payload.advertiser : "미지정",
    author: isString(payload.author) ? payload.author : payload.assignee ?? "미지정",
    category: isString(payload.category) ? payload.category : "미분류",
    submittedAt: sentAt,
    sentAt,
    status: payload.status,
    judgment: payload.judgment,
    assignee: payload.assignee,
    processedAt: payload.processedAt,
    ownerId: payload.ownerId,
    copy: isString(payload.copy) ? payload.copy : undefined,
  };
}

function parseEmployeeList(payload: unknown): Employee[] {
  if (!Array.isArray(payload)) throw createApiError("invalid-payload", "직원 목록 응답 형식이 올바르지 않습니다.", payload);
  return payload.map(parseEmployee);
}

function parseEmployee(payload: unknown): Employee {
  if (!isRecord(payload) || !isString(payload.id) || !isString(payload.name) || !isEmployeeDepartment(payload.department) || !isString(payload.email) || !isString(payload.phone) || !isEmployeeStatus(payload.status)) throw createApiError("invalid-payload", "직원 응답 형식이 올바르지 않습니다.", payload);
  return { id: payload.id, name: payload.name, department: payload.department, email: payload.email, phone: payload.phone, status: payload.status };
}

function parseEmployeeDeleteResult(payload: unknown): EmployeeDeleteResult {
  if (!isRecord(payload) || !isString(payload.employeeId)) throw createApiError("invalid-payload", "직원 삭제 응답 형식이 올바르지 않습니다.", payload);
  return { employeeId: payload.employeeId };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isString(value: unknown): value is string {
  return typeof value === "string";
}

function isNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isBoolean(value: unknown): value is boolean {
  return typeof value === "boolean";
}

function isStringOrNull(value: unknown): value is string | null {
  return value === null || isString(value);
}

function isReviewStatus(value: unknown): value is ReviewTask["status"] {
  return value === "waiting" || value === "in-progress" || value === "completed" || value === "first-review-completed" || value === "second-review-completed" || value === "legal-review" || value === "marketing-completed-approved" || value === "marketing-completed-rejected" || value === "legal-pending" || value === "legal-in-progress" || value === "legal-completed-approved" || value === "legal-completed-rejected" || value === "legal-completed-needs-revision" || value === "legal-completed-continuable" || value === "marketing-cancelled";
}

function isReviewReportStage(value: unknown): value is ReviewReportStage { return value === "first-review" || value === "second-review" || value === "legal-review" || value === "completed" || value === "marketing" || value === "legal"; }
function isEmployeeDepartment(value: unknown): value is Employee["department"] { return value === "marketing" || value === "legal"; }
function isEmployeeStatus(value: unknown): value is Employee["status"] { return value === "active" || value === "inactive"; }

function isReviewJudgment(value: unknown): value is ReviewTask["judgment"] {
  return value === "pending" || value === "approved" || value === "rejected" || value === "hold";
}

function isCheckFindingSeverity(value: unknown): value is CheckFinding["severity"] {
  return value === "violation-suspected" || value === "ambiguous" || value === "safe";
}

function isDepartment(value: unknown): value is Account["department"] {
  return value === "legal" || value === "marketing" || value === "quality" || value === "unknown";
}

function isUserRole(value: unknown): value is Account["role"] {
  return value === "admin" || value === "reviewer" || value === "viewer";
}

function isApiError(value: unknown): value is ApiError {
  return isRecord(value) && (value.kind === "network" || value.kind === "http" || value.kind === "invalid-payload" || value.kind === "unknown");
}
