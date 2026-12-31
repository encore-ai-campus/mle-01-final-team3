import { createApiError } from "./errors";
import type { RunEvent, RunEventsResponse } from "./runEvents";

export interface RunEventStreamHandlers {
  onEvent: (event: RunEvent) => void;
  /** 실행이 끝나 서버가 연결을 닫음 */
  onEnd: (runStatus: string) => void;
  /** 연결 실패 (다시 연결하지 않음) */
  onError: () => void;
}
import type { RestClient } from "./restClient";
import type { NeededInfo, ProductInfo } from "./suggestionChat";
import {
  parseBackendReviewDetail,
  parseBackendDashboard,
  parseLegalActionResult,
  parseLegalOpinionResult,
  parseLegalSubmissionDetail,
  parseLegalSubmissionListResponse,
  parseNotificationListResponse,
  parseNotificationReadAllResponse,
  parseNotificationSummary,
  parseReportVersions,
  parseRuleCheck,
  parseReviewListResponse,
  type AttachmentUploadResult,
  type BackendReviewDetail,
  type BackendDashboard,
  type CreateReviewInput,
  type LegalActionResult,
  type LegalOpinionResult,
  type LegalSubmissionDetail,
  type LegalSubmissionListQuery,
  type LegalSubmissionListResponse,
  type NotificationListResponse,
  type NotificationSummary,
  type ReportVersions,
  type ReviewAccepted,
  type ReviewClosed,
  type ReviewCloseType,
  type ReviewListQuery,
  type ReviewListResponse,
  type ReviewRun,
  type RuleCheck,
} from "./reviewFlowTypes";

export type {
  AttachmentUploadResult,
  BackendReviewDetail,
  BackendDashboard,
  CreateReviewInput,
  LegalActionResult,
  LegalOpinionResult,
  LegalSubmissionDetail,
  LegalSubmissionListQuery,
  LegalSubmissionListResponse,
  NotificationListResponse,
  NotificationSummary,
  ReviewAccepted,
  ReviewClosed,
  ReviewCloseType,
  ReviewListQuery,
  ReviewListResponse,
  ReviewRun,
} from "./reviewFlowTypes";

/** POST /reviews/{reviewId}/ra-runs 본문. emphasisPoints는 "원재료"처럼 한글 이름으로 보낸다. */
export interface SuggestionRequestInput {
  emphasisPoints: string[];
  baseCopy: string | null;
  additionalProductInfo: ProductInfo;
  skippedInfo: NeededInfo[];
}

export interface ReviewFlowApi {
  uploadAttachment(file: File, purpose?: string): Promise<AttachmentUploadResult>;
  downloadAttachment(attachmentId: string): Promise<Blob>;
  createReview(input: CreateReviewInput, idempotencyKey?: string): Promise<ReviewAccepted>;
  listReviews(query?: ReviewListQuery): Promise<ReviewListResponse>;
  listLegalSubmissions(query?: LegalSubmissionListQuery): Promise<LegalSubmissionListResponse>;
  listNotifications(query?: { cursor?: string }): Promise<NotificationListResponse>;
  markNotificationsRead(): Promise<void>;
  /** [알림 비우기] 내 알림 전부 DB에서 삭제 (12/31) */
  clearNotifications(): Promise<void>;
  getNotificationSummary(): Promise<NotificationSummary>;
  markMenuSeen(menu: "INBOX" | "SENT_LIST"): Promise<NotificationSummary>;
  getDashboard(): Promise<BackendDashboard>;
  getReview(reviewId: string): Promise<BackendReviewDetail>;
  /** version을 주면 그 이전 버전의 PDF */
  downloadReport(reviewId: string, submissionId?: string, version?: number): Promise<Blob>;
  /** 버전 이력 (마케팅) */
  getReviewVersions(reviewId: string): Promise<ReportVersions>;
  /** 버전 이력 (법무, 요청받은 버전까지). 검토를 시작시키지 않는다 */
  getSubmissionVersions(submissionId: string): Promise<ReportVersions>;
  getLegalSubmission(submissionId: string): Promise<LegalSubmissionDetail>;
  /** 사내 규칙 [다시 확인]. 대조한 적이 없거나 실패한 건만 새로 대조한다 */
  recheckRules(submissionId: string): Promise<RuleCheck>;
  getRun(runId: string): Promise<ReviewRun>;
  getRunEvents(runId: string, afterSeq?: number): Promise<RunEventsResponse>;
  /** 진행 기록을 SSE로 생기는 대로 받는다. 돌려준 함수를 부르면 연결을 닫는다. 연결할 수 없으면 onError (그때는 getRunEvents로 조회) */
  streamRunEvents?(runId: string, afterSeq: number, handlers: RunEventStreamHandlers): () => void;
  retryRun(runId: string, idempotencyKey?: string): Promise<ReviewAccepted>;
  requestRecommendation(reviewId: string, idempotencyKey?: string): Promise<ReviewAccepted>;
  /** AI 추천 문구 창의 추천 요청. 같은 ra-runs에 강조할 내용·바탕 문구·추가 제품 정보를 담아 보낸다. */
  requestSuggestion(reviewId: string, input: SuggestionRequestInput, idempotencyKey?: string): Promise<ReviewAccepted>;
  /** text: 사용자가 고르거나 고친 문구. 비우면 백엔드가 첫 번째 추천 문구로 재심의한다. */
  recheckSuggestion(reviewId: string, runId: string, idempotencyKey?: string, text?: string): Promise<ReviewAccepted>;
  dismissSuggestion(reviewId: string, runId: string): Promise<BackendReviewDetail>;
  closeReview(reviewId: string, closeType: ReviewCloseType, idempotencyKey?: string, publishedText?: string): Promise<ReviewClosed>;
  startLegalReview(submissionId: string): Promise<LegalActionResult>;
  sendLegalOpinion(submissionId: string, reason: string, idempotencyKey?: string, factEvidence?: { text: string; evidence: string }[]): Promise<LegalOpinionResult>;
}

export class RestReviewFlowApi implements ReviewFlowApi {
  private pendingSummary: Promise<NotificationSummary> | null = null;

  public constructor(private readonly client: RestClient) {}

  public async uploadAttachment(file: File, purpose = "AD_COPY"): Promise<AttachmentUploadResult> {
    const body = new FormData();
    body.append("file", file);
    body.append("purpose", purpose);
    const response = await this.client.request<unknown>("attachments", { method: "POST", body });
    const payload = requireRecord(response.data);
    if (!isString(payload.attachmentId) || !isString(payload.filename) || !isNumber(payload.size)) {
      throw invalidPayload(response.data);
    }
    return { attachmentId: payload.attachmentId, filename: payload.filename, size: payload.size };
  }

  public async downloadAttachment(attachmentId: string): Promise<Blob> {
    return (await this.client.requestBlob(`attachments/${encodeURIComponent(attachmentId)}`)).data;
  }

  public async createReview(input: CreateReviewInput, idempotencyKey = createIdempotencyKey()): Promise<ReviewAccepted> {
    const response = await this.client.request<unknown>("reviews", {
      method: "POST",
      body: {
        title: input.title,
        productCategory: input.productCategory,
        ...(input.recognitionNo ? { recognitionNo: input.recognitionNo } : {}),
        // 입력하지 않은 칸은 빼고 보낸다. 빈 문자열이면 백엔드가 422로 막는다
        ...(input.netWeight?.trim() ? { netWeight: input.netWeight.trim() } : {}),
        ...(input.shelfLife?.trim() ? { shelfLife: input.shelfLife.trim() } : {}),
        text: input.text,
        channel: input.channel,
        mainIngredients: input.mainIngredients ?? [],
        attachmentIds: input.attachmentIds ?? [],
      },
      headers: { "Idempotency-Key": idempotencyKey },
    });
    return parseAccepted(response.data, response.location);
  }

  public async listReviews(query: ReviewListQuery = {}): Promise<ReviewListResponse> {
    return parseReviewListResponse((await this.client.request<unknown>(`reviews${toQuery(query)}`)).data);
  }

  public async listLegalSubmissions(query: LegalSubmissionListQuery = {}): Promise<LegalSubmissionListResponse> {
    return parseLegalSubmissionListResponse((await this.client.request<unknown>(`legal-submissions${toQuery(query)}`)).data);
  }

  public async listNotifications(query: { cursor?: string } = {}): Promise<NotificationListResponse> {
    return parseNotificationListResponse((await this.client.request<unknown>(`notifications${toQuery({ limit: 100, ...query })}`)).data);
  }

  public async markNotificationsRead(): Promise<void> {
    parseNotificationReadAllResponse((await this.client.request<unknown>("notifications/read-all", { method: "POST" })).data);
    this.pendingSummary = null; // 읽음 처리 전에 보낸 요청의 결과는 다시 쓰지 않는다
  }

  public async clearNotifications(): Promise<void> {
    await this.client.request<unknown>("notifications", { method: "DELETE" });
    this.pendingSummary = null;
  }

  /** 종과 사이드바가 같은 순간에 부르므로, 진행 중인 요청이 있으면 그 결과를 함께 쓴다 */
  public getNotificationSummary(): Promise<NotificationSummary> {
    if (this.pendingSummary) return this.pendingSummary;
    const request = this.client.request<unknown>("notifications/summary")
      .then((response) => parseNotificationSummary(response.data))
      .finally(() => { if (this.pendingSummary === request) this.pendingSummary = null; });
    this.pendingSummary = request;
    return request;
  }

  public async markMenuSeen(menu: "INBOX" | "SENT_LIST"): Promise<NotificationSummary> {
    return parseNotificationSummary((await this.client.request<unknown>("notifications/menu-seen", { method: "POST", body: { menu } })).data);
  }

  public async getDashboard(): Promise<BackendDashboard> {
    return parseBackendDashboard((await this.client.request<unknown>("dashboard?recentLimit=10")).data);
  }

  public async getReview(reviewId: string): Promise<BackendReviewDetail> {
    return parseBackendReviewDetail((await this.client.request<unknown>(`reviews/${encodeURIComponent(reviewId)}`)).data);
  }

  public async downloadReport(reviewId: string, submissionId?: string, version?: number): Promise<Blob> {
    const path = submissionId
      ? `legal-submissions/${encodeURIComponent(submissionId)}/report.pdf`
      : `reviews/${encodeURIComponent(reviewId)}/report.pdf`;
    return (await this.client.requestBlob(`${path}${toQuery({ version })}`)).data;
  }

  public async getReviewVersions(reviewId: string): Promise<ReportVersions> {
    return parseReportVersions((await this.client.request<unknown>(`reviews/${encodeURIComponent(reviewId)}/versions`)).data);
  }

  public async getSubmissionVersions(submissionId: string): Promise<ReportVersions> {
    return parseReportVersions((await this.client.request<unknown>(`legal-submissions/${encodeURIComponent(submissionId)}/versions`)).data);
  }

  public async getLegalSubmission(submissionId: string): Promise<LegalSubmissionDetail> {
    return parseLegalSubmissionDetail((await this.client.request<unknown>(`legal-submissions/${encodeURIComponent(submissionId)}`)).data);
  }

  public async recheckRules(submissionId: string): Promise<RuleCheck> {
    const { data } = await this.client.request<unknown>(`legal-submissions/${encodeURIComponent(submissionId)}/rule-check`, { method: "POST" });
    return parseRuleCheck(data, data);
  }

  public async getRun(runId: string): Promise<ReviewRun> {
    const payload = requireRecord((await this.client.request<unknown>(`review-runs/${encodeURIComponent(runId)}`)).data);
    if (!isString(payload.reviewId) || !isString(payload.runId) || !isReviewStage(payload.stage) || !isRunStatus(payload.runStatus) || !isNumber(payload.attempt) || !isString(payload.updatedAt) || !isStringOrNull(payload.startedAt) || !isStringOrNull(payload.finishedAt) || !isRunError(payload.error)) {
      throw invalidPayload(payload);
    }
    return payload as unknown as ReviewRun;
  }

  public async getRunEvents(runId: string, afterSeq = 0): Promise<RunEventsResponse> {
    const payload = requireRecord((await this.client.request<unknown>(`review-runs/${encodeURIComponent(runId)}/events?afterSeq=${afterSeq}`)).data);
    if (payload.runId !== runId || !isRunStatus(payload.runStatus) || !Array.isArray(payload.items) || !Number.isInteger(payload.lastSeq) || Number(payload.lastSeq) < afterSeq) throw invalidPayload(payload);
    let last = afterSeq;
    for (const item of payload.items) {
      if (!isRecord(item) || !Number.isInteger(item.seq) || Number(item.seq) <= last || !isString(item.step) || !isString(item.status) || !isString(item.occurredAt)) throw invalidPayload(payload);
      last = Number(item.seq);
    }
    if (payload.items.length && payload.lastSeq !== last) throw invalidPayload(payload);
    return payload as unknown as RunEventsResponse;
  }

  public streamRunEvents(runId: string, afterSeq: number, { onEvent, onEnd, onError }: RunEventStreamHandlers): () => void {
    if (typeof EventSource === "undefined") { onError(); return () => undefined; }
    const source = new EventSource(this.client.url(`review-runs/${encodeURIComponent(runId)}/events/stream?afterSeq=${afterSeq}`), { withCredentials: true });
    let closed = false;
    const close = () => { closed = true; source.close(); };
    source.addEventListener("progress", (message) => {
      try {
        const event = JSON.parse((message as MessageEvent<string>).data) as RunEvent;
        if (Number.isInteger(event.seq) && isString(event.step)) onEvent(event);
      } catch { /* 깨진 기록 한 건은 건너뛴다 */ }
    });
    source.addEventListener("end", (message) => {
      close();
      try { onEnd(String((JSON.parse((message as MessageEvent<string>).data) as { runStatus?: unknown }).runStatus ?? "")); } catch { onEnd(""); }
    });
    // 잠깐 끊기면 브라우저가 Last-Event-ID로 다시 붙는다. 아예 닫히면(401·404·서버 오류) 조회 방식으로 넘긴다
    source.onerror = () => { if (!closed && source.readyState === EventSource.CLOSED) { close(); onError(); } };
    return close;
  }

  public async retryRun(runId: string, idempotencyKey = createIdempotencyKey()): Promise<ReviewAccepted> {
    return this.postAccepted(`review-runs/${encodeURIComponent(runId)}/retry`, idempotencyKey);
  }

  public async requestRecommendation(reviewId: string, idempotencyKey = createIdempotencyKey()): Promise<ReviewAccepted> {
    return this.postAccepted(`reviews/${encodeURIComponent(reviewId)}/ra-runs`, idempotencyKey);
  }

  public async requestSuggestion(reviewId: string, input: SuggestionRequestInput, idempotencyKey = createIdempotencyKey()): Promise<ReviewAccepted> {
    return this.postAccepted(`reviews/${encodeURIComponent(reviewId)}/ra-runs`, idempotencyKey, {
      emphasisPoints: input.emphasisPoints,
      baseCopy: input.baseCopy,
      additionalProductInfo: input.additionalProductInfo,
      skippedInfo: input.skippedInfo, // 12/29: 빠져 있어서 Agent가 늘 정보 부족으로 멈췄다
    });
  }

  public async recheckSuggestion(reviewId: string, runId: string, idempotencyKey = createIdempotencyKey(), text?: string): Promise<ReviewAccepted> {
    return this.postAccepted(`reviews/${encodeURIComponent(reviewId)}/ra-runs/${encodeURIComponent(runId)}/recheck`, idempotencyKey, text ? { text } : undefined);
  }

  public async dismissSuggestion(reviewId: string, runId: string): Promise<BackendReviewDetail> {
    return parseBackendReviewDetail((await this.client.request<unknown>(`reviews/${encodeURIComponent(reviewId)}/ra-runs/${encodeURIComponent(runId)}/dismiss`, { method: "POST" })).data);
  }

  public async closeReview(reviewId: string, closeType: ReviewCloseType, idempotencyKey = createIdempotencyKey(), publishedText?: string): Promise<ReviewClosed> {
    const payload = requireRecord((await this.client.request<unknown>(`reviews/${encodeURIComponent(reviewId)}/close`, {
      method: "POST",
      body: publishedText === undefined ? { closeType } : { closeType, publishedText },
      headers: { "Idempotency-Key": idempotencyKey },
    })).data);
    if (!isString(payload.reviewId) || payload.closeType !== closeType || !isString(payload.closedAt)) throw invalidPayload(payload);
    return { reviewId: payload.reviewId, closeType, closedAt: payload.closedAt };
  }

  public async startLegalReview(submissionId: string): Promise<LegalActionResult> {
    return parseLegalActionResult((await this.client.request<unknown>(`legal-submissions/${encodeURIComponent(submissionId)}/start`, { method: "POST" })).data);
  }

  public async sendLegalOpinion(submissionId: string, reason: string, idempotencyKey = createIdempotencyKey(), factEvidence: { text: string; evidence: string }[] = []): Promise<LegalOpinionResult> {
    const response = await this.client.request<unknown>(`legal-submissions/${encodeURIComponent(submissionId)}/opinion`, {
      method: "POST",
      body: factEvidence.length ? { reason, factEvidence } : { reason },
      headers: { "Idempotency-Key": idempotencyKey },
    });
    return parseLegalOpinionResult(response.data);
  }

  private async postAccepted(path: string, idempotencyKey: string, body?: Record<string, unknown>): Promise<ReviewAccepted> {
    const response = await this.client.request<unknown>(path, {
      method: "POST",
      ...(body ? { body } : {}),
      headers: { "Idempotency-Key": idempotencyKey },
    });
    return parseAccepted(response.data, response.location);
  }
}

function parseAccepted(payload: unknown, location: string | null): ReviewAccepted {
  const record = requireRecord(payload);
  if (!isString(record.reviewId) || !isString(record.runId) || !isReviewStage(record.stage) || !isRunStatus(record.runStatus)) {
    throw invalidPayload(payload);
  }
  return { reviewId: record.reviewId, runId: record.runId, stage: record.stage, runStatus: record.runStatus, location };
}

function requireRecord(value: unknown): Record<string, unknown> {
  if (!isRecord(value)) throw invalidPayload(value);
  return value;
}

function invalidPayload(payload: unknown) {
  return createApiError("invalid-payload", "검토 API 응답 형식이 올바르지 않습니다.", payload);
}

function toQuery(query: object): string {
  const params = new URLSearchParams();
  Object.entries(query).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  });
  const serialized = params.toString();
  return serialized ? `?${serialized}` : "";
}

function createIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return `frontend-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function isRecord(value: unknown): value is Record<string, unknown> { return typeof value === "object" && value !== null; }
function isString(value: unknown): value is string { return typeof value === "string"; }
function isNumber(value: unknown): value is number { return typeof value === "number" && Number.isFinite(value); }
function isStringOrNull(value: unknown): value is string | null { return value === null || isString(value); }
function isReviewStage(value: unknown): value is ReviewRun["stage"] { return value === "AI_SCREENING" || value === "RA_SUGGEST" || value === "RA_RECHECK"; }
function isRunStatus(value: unknown): value is ReviewRun["runStatus"] { return value === "QUEUED" || value === "RUNNING" || value === "SUCCEEDED" || value === "FAILED"; }
function isRunError(value: unknown): boolean {
  return value === null || (isRecord(value) && isString(value.code) && isString(value.message) && typeof value.retryable === "boolean");
}
