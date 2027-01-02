import { createApiError } from "./errors";
import type { GuardrailReply, NeededInfo, ProductInfo, SuggestionResult } from "./suggestionChat";

export type ProductCategory = "HEALTH_FUNCTIONAL_FOOD" | "GENERAL_FOOD" | "CHILDREN_PREFERRED_FOOD";
export type ReviewChannel = "DETAIL_PAGE" | "SNS" | "BANNER";
export type ReviewStage = "AI_SCREENING" | "RA_SUGGEST" | "RA_RECHECK" | "LEGAL_REVIEW";
export type RunStatus = "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED";
export type ReportDecision = "SUITABLE" | "UNSUITABLE";
export type LegalStatus = "NOT_SENT" | "PENDING" | "IN_REVIEW" | "OPINION_SENT";
export type AllowedAction =
  | "RUN_RA"
  | "RETRY_RUN"
  | "RECHECK_SUGGESTION"
  | "DISMISS_SUGGESTION"
  | "PUBLISH"
  | "CANCEL"
  | "START_LEGAL_REVIEW"
  | "SEND_OPINION";

export interface ReviewAuthor {
  userId: string;
  name: string;
}

export interface ReviewSource {
  title: string;
  reference: string;
  url: string | null;
  lawText: string | null;
  noticeNo: string | null;
  effectiveDate: string | null;
  conditions?: string[];
  documentId?: string | null;
  chunkId?: string | null;
  evidenceId?: string | null;
  sourcePage?: number | null;
  sourceSpan?: string | null;
  documentVersion?: string | null;
  hierarchy?: EvidenceHierarchy | null;
}

export interface EvidenceHierarchy {
  documentId: string;
  targetChunkId: string;
  complete: boolean;
  issues: string[];
  nodes: {
    id: string;
    nodeType: "DOCUMENT" | "ARTICLE" | "PARAGRAPH" | "ITEM" | "SUBITEM" | "APPENDIX" | "CHUNK";
    label: string;
    documentId: string;
    parentId: string | null;
    article: number | string | null;
    paragraph: number | string | null;
    item: number | string | null;
    subitem: number | string | null;
    sourcePage: number | null;
    sourceSpan: string | null;
    documentVersion: string | null;
  }[];
  edges: { type: "PARENT" | "BELONGS_TO_DOCUMENT"; fromId: string; toId: string;
    direction: "OUTGOING"; basis: "CHUNK_METADATA" }[];
}

export interface ReferenceCase {
  title: string;
  summary: string;
  caseRef: string | null;
  caseDate: string | null;
  url: string | null;
  sourcePage?: number | null;
}

export interface EvidencePath {
  originChunkId: string;
  targetChunkId: string;
  steps: { kind: "SEARCH" | "CHUNK" | "RELATION" | "VIOLATION_TYPE"; id: string; label: string;
    fromId?: string | null; toId?: string | null; direction?: "OUTGOING" | "INCOMING" | null;
    nodeType?: "LEGAL_PROVISION" | "VIOLATION_TYPE" | "CHUNK" | null; code?: string | null; ruleVersion?: string | null }[];
}

export interface CandidateAudit {
  rejectedCandidates: {
    chunkId: string;
    target: "LEGAL_PROVISION" | "REFERENCE_CASE";
    stage: "LEGAL_GUARD" | "NARROWING" | "FINAL_SELECTION" | "GRAPH_EXPANSION" | "SOURCE_VERIFICATION";
    reasonCode: "R012_CONDITION_NOT_MET" | "PRODUCT_CONFLICT" | "JUDGMENT_NARROWING" | "SELECTION_NOT_RETAINED"
      | "DUPLICATE" | "CHUNK_NOT_FOUND" | "ORIGIN_NOT_SELECTED" | "OUT_OF_SCOPE" | "CHUNK_TYPE_FILTERED"
      | "DATE_POLICY_EXCLUDED" | "SOURCE_UNVERIFIABLE" | "GRAPH_CANDIDATE_ERROR";
    source: "original" | "judgment" | "graph";
    requestId: string | null;
    rank: number | null;
    score: number | null;
    scoreType: "RETRIEVAL" | "RRF" | "INHERITED" | "NOT_SCORED";
    originChunkId: string | null;
    returned: boolean;
    /** 문서 이름·조문(쪽) 위치. 검색 쪽이 12/24부터 기록 (예전 기록엔 없음) */
    title?: string | null;
    label?: string | null;
  }[];
  totalRejected: number;
  truncated: boolean;
  reasonCounts: Record<string, number>;
  coverage: "RETRIEVED_AND_GRAPH_CANDIDATES";
}

export interface ReviewFinding {
  sentenceId: string;
  text: string;
  decision: ReportDecision;
  rationale: string;
  violationCode: string | null;
  sources: ReviewSource[];
  referenceCases: ReferenceCase[];
  alternativeText: string | null;
  evidencePaths?: EvidencePath[];
  candidateAudit?: CandidateAudit | null;
}

/** "법무 검토 필요" 표시 이유. 판정(decision)과 별개다 */
export interface LegalCheckFlag {
  rule: string;
  message: string;
}

export interface ReviewReport {
  runId: string;
  stage: "AI_SCREENING" | "RA_RECHECK";
  version: number;
  reviewedText: string;
  decision: ReportDecision;
  summary: string;
  improvementNote: string | null;
  findings: ReviewFinding[];
  /** 1건 이상이면 "법무 검토 필요"로 표시한다. 예전 백엔드 응답에는 없다 */
  legalCheckFlags?: LegalCheckFlag[];
}

export type PreviousReport = Pick<ReviewReport, "version" | "decision" | "reviewedText"> & Partial<ReviewReport>;

export interface Suggestion {
  runId: string;
  text: string;
  rationale: string;
  createdAt: string;
}

export interface LegalInfo {
  submissionId: string;
  legalStatus: Exclude<LegalStatus, "NOT_SENT">;
  reviewer: ReviewAuthor | null;
  sentAt: string;
  /** 담당자가 처음 열어 검토가 시작된 시각 (법무 보고서에서만 채운다) */
  startedAt?: string | null;
  decidedAt: string | null;
  reason: string | null;
}

/** 버전 이력의 보고서 한 건. legal은 그 보고서로 한 법무 요청 */
export interface ReportVersion extends ReviewReport {
  createdAt: string | null;
  legal: LegalInfo | null;
}

export interface ReportVersions {
  reviewId: string;
  title: string;
  productCategory: ProductCategory;
  author: ReviewAuthor | null;
  /** 검토 건의 가장 최근 버전. 법무는 요청받은 버전까지만 items로 받으므로 items[0]보다 클 수 있다 */
  latestVersion: number | null;
  /** 최신 버전부터 */
  items: ReportVersion[];
}

export interface BackendReviewDetail {
  reviewId: string;
  recognitionNo?: string | null;
  /** 실제 내용량·소비기한. 없으면 null. 예전 백엔드 응답에는 없을 수 있다. */
  netWeight?: string | null;
  shelfLife?: string | null;
  title: string;
  productCategory: ProductCategory;
  channel: ReviewChannel;
  mainIngredients: string[];
  text: string;
  /** 지금(또는 마지막으로) 심의하는 문구. 재심의면 추천·직접 수정 문구, 그 외는 원문. 예전 백엔드 응답에는 없을 수 있다. */
  reviewingText?: string;
  attachments?: BackendReviewAttachment[];
  author: ReviewAuthor | null;
  createdAt: string;
  runStatus: RunStatus | null;
  latestRunId: string | null;
  report: ReviewReport | null;
  previousReport: PreviousReport | null;
  suggestion: Suggestion | null;
  legal: LegalInfo | null;
  closeType: "ENDED" | "PUBLISHED" | "CANCELED" | null;
  closedAt: string | null;
  allowedActions: AllowedAction[];
  /** AI 추천 문구 창의 추천 기록. 오래된 순, 작성자에게만 채워진다. */
  suggestionHistory?: SuggestionHistoryEntry[];
  /** 추천 창에서 보완해 검토 건에 저장된 제품 정보. 작성자에게만 채워진다. */
  additionalProductInfo?: ProductInfo;
}

export interface SuggestionHistoryEntry {
  runId: string;
  runStatus: RunStatus;
  emphasisPoints: string[];
  baseCopy: string | null;
  /** [이 내용 빼고 추천받기]로 뺀 정보 */
  skippedInfo?: NeededInfo[];
  suggestion: SuggestionResult | null;
  reply: GuardrailReply | null;
  canRecheck: boolean;
  error: { code: string; message: string; retryable: boolean } | null;
  createdAt: string;
}

export interface ReviewListItem {
  reviewId: string;
  title: string;
  version: number | null;
  productCategory: ProductCategory;
  author: ReviewAuthor | null;
  stage: ReviewStage | null;
  decision: ReportDecision | null;
  result: ReportDecision | "LEGAL_OPINION_SENT" | "ENDED" | "PUBLISHED" | "CANCELED" | null;
  runStatus: RunStatus | null;
  latestRunId: string | null;
  reportRunId: string | null;
  legalStatus: LegalStatus | null;
  submissionId: string | null;
  closeType: "ENDED" | "PUBLISHED" | "CANCELED" | null;
  createdAt: string;
  updatedAt: string;
  sentAt: string | null;
  decidedAt: string | null;
  closedAt: string | null;
  allowedActions: AllowedAction[];
}

export interface LegalSubmissionListItem {
  submissionId: string;
  reviewId: string;
  title: string | null;
  /** 요청한 보고서 버전. 2 이상이면 이전 버전이 있다. 예전 백엔드 응답에는 없다 */
  version?: number | null;
  reportRunId: string | null;
  stage: "AI_SCREENING" | "RA_RECHECK" | null;
  decision: ReportDecision | null;
  /** "법무 검토 필요" 표시. 예전 백엔드 응답에는 없다 */
  needsLegalCheck?: boolean;
  /** 걸린 사내 규칙 번호 (R-1). 예전 백엔드 응답에는 없다 */
  ruleCodes?: string[];
  legalStatus: Exclude<LegalStatus, "NOT_SENT">;
  reviewer: ReviewAuthor | null;
  sentAt: string;
  decidedAt: string | null;
  allowedActions: Extract<AllowedAction, "START_LEGAL_REVIEW" | "SEND_OPINION">[];
}

export interface ReviewListResponse {
  items: ReviewListItem[];
  nextCursor: string | null;
}

export interface LegalSubmissionListResponse {
  items: LegalSubmissionListItem[];
  nextCursor: string | null;
}

export type BackendDashboardRole = "ADMIN" | "MARKETING" | "LEGAL";
export type BackendDashboardSummary =
  | { completedReviews: number; raReviews: number; legalSentReviews: number }
  | { receivedThisMonth: number; opinionSentThisMonth: number };
export type BackendDashboardTasks =
  | { legalWaiting?: number; unsuitableToAct: number; opinionToCheck: number; suggestionToCheck: number }
  | { pending: number; inReview: number; completedToday: number };
export type BackendDashboardRow = ReviewListItem | LegalSubmissionListItem;

export interface BackendDashboard {
  role: BackendDashboardRole;
  asOf: string;
  summary: BackendDashboardSummary;
  tasks: BackendDashboardTasks;
  recentReports: BackendDashboardRow[];
}

/** 대조한 사내 규칙 1개. 안 걸린 규칙(hit=false)도 온다 */
export interface RuleCheckResult { ruleId: string; code: string; rule: string; lawRefs: string[]; hit: boolean; matches: { phrase: string; text: string }[] }
/** 보고서가 접수될 때 사내 규칙과 대조한 결과 (법무만) */
export interface RuleCheck { status: "DONE" | "FAILED"; results: RuleCheckResult[] }

/** 등록 정보와 일치하지만 확인되지 않은 말. 법무가 증빙을 모두 적어야 게시할 수 있다 */
export interface FactEvidenceItem { text: string; registered: string; needed: string; evidence: string | null }
export interface FactEvidence { items: FactEvidenceItem[]; confirmed: boolean }

export interface LegalSubmissionDetail {
  submissionId: string;
  recognitionNo?: string | null;
  netWeight?: string | null;
  shelfLife?: string | null;
  reviewId: string;
  title: string;
  productCategory: ProductCategory;
  channel: ReviewChannel;
  mainIngredients: string[];
  text: string;
  attachments?: BackendReviewAttachment[];
  sender: ReviewAuthor | null;
  sentAt: string;
  reportRunId: string;
  stage: "AI_SCREENING" | "RA_RECHECK";
  decision: ReportDecision;
  report: ReviewReport;
  /** 직전 버전의 {version, decision, reviewedText}. 1차 보고서면 null */
  previousReport: PreviousReport | null;
  /** null이면 대조한 적이 없는 건, undefined면 예전 백엔드 응답 */
  ruleCheck?: RuleCheck | null;
  /** 이 건으로 만든 사내 규칙 초안·규칙. 없으면 null, undefined면 예전 백엔드 응답 */
  ruleDraft?: { ruleId: string; code: string | null; status: string } | null;
  /** 증빙으로 확인할 말. 없으면 null, undefined면 예전 백엔드 응답 */
  factEvidence?: FactEvidence | null;
  legalStatus: Exclude<LegalStatus, "NOT_SENT">;
  reviewer: ReviewAuthor | null;
  startedAt: string | null;
  decidedAt: string | null;
  reason: string | null;
  allowedActions: Extract<AllowedAction, "START_LEGAL_REVIEW" | "SEND_OPINION">[];
}

export interface BackendReviewAttachment {
  attachmentId: string;
  filename: string;
  size: number;
}

export interface LegalActionResult {
  submissionId: string;
  legalStatus: Exclude<LegalStatus, "NOT_SENT">;
  reviewer: ReviewAuthor | null;
  startedAt: string | null;
  allowedActions: Extract<AllowedAction, "SEND_OPINION">[];
}

export interface LegalOpinionResult {
  submissionId: string;
  legalStatus: "OPINION_SENT";
  reviewer: ReviewAuthor | null;
  decidedAt: string;
  reason: string;
  allowedActions: [];
}

export interface ReviewRun {
  reviewId: string;
  runId: string;
  stage: Exclude<ReviewStage, "LEGAL_REVIEW">;
  runStatus: RunStatus;
  attempt: number;
  updatedAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  error: { code: string; message: string; retryable: boolean } | null;
}

export interface ReviewAccepted {
  reviewId: string;
  runId: string;
  stage: Exclude<ReviewStage, "LEGAL_REVIEW">;
  runStatus: RunStatus;
  location: string | null;
}

export type ReviewCloseType = "ENDED" | "PUBLISHED" | "CANCELED";

export interface ReviewClosed {
  reviewId: string;
  closeType: ReviewCloseType;
  closedAt: string;
}

export interface CreateReviewInput {
  title: string;
  recognitionNo?: string;
  /** 입력하지 않으면 요청에서 뺀다 (빈 문자열을 보내지 않는다) */
  netWeight?: string;
  shelfLife?: string;
  productCategory: ProductCategory;
  text: string;
  channel: ReviewChannel;
  mainIngredients?: string[];
  attachmentIds?: string[];
}

export interface AttachmentUploadResult {
  attachmentId: string;
  filename: string;
  size: number;
}

export interface BackendNotification {
  notificationId: string;
  type: string;
  message: string;
  target: string | null;
  createdAt: string;
  readAt: string | null;
}

export interface NotificationListResponse {
  items: BackendNotification[];
  nextCursor: string | null;
}

export interface NotificationReadAllResponse {
  unreadCount: number;
}

export interface NotificationSummary {
  unreadCount: number;
  menuBadges: { inbox: boolean; sentList: boolean };
}

export interface ReviewListQuery {
  view?: "ALL" | "SENT";
  q?: string;
  productCategory?: ProductCategory;
  stage?: ReviewStage;
  result?: ReviewListItem["result"];
  decision?: ReportDecision;
  legalStatus?: LegalStatus;
  author?: string;
  action?: AllowedAction;
  cursor?: string;
  limit?: number;
}

export interface LegalSubmissionListQuery {
  q?: string;
  status?: Exclude<LegalStatus, "NOT_SENT">;
  reviewer?: string;
  decidedPeriod?: "TODAY" | "LAST_7_DAYS";
  cursor?: string;
  limit?: number;
}

export function parseReviewListResponse(payload: unknown): ReviewListResponse {
  const record = requireRecord(payload, "검토 목록 응답");
  return { items: readArray(record.items, "items", payload).map((item) => parseReviewListItem(item, payload)), nextCursor: readNullableString(record.nextCursor, "nextCursor", payload) };
}

export function parseNotificationListResponse(payload: unknown): NotificationListResponse {
  const record = requireRecord(payload, "notifications response");
  return {
    items: readArray(record.items, "items", payload).map((item) => {
      const notification = requireRecord(item, "notifications[]");
      return {
        notificationId: readString(notification.notificationId, "notifications[].notificationId", payload),
        type: readString(notification.type, "notifications[].type", payload),
        message: readString(notification.message, "notifications[].message", payload),
        target: readNullableString(notification.target, "notifications[].target", payload),
        createdAt: readString(notification.createdAt, "notifications[].createdAt", payload),
        readAt: readNullableString(notification.readAt, "notifications[].readAt", payload),
      };
    }),
    nextCursor: readNullableString(record.nextCursor, "nextCursor", payload),
  };
}

export function parseNotificationReadAllResponse(payload: unknown): NotificationReadAllResponse {
  const record = requireRecord(payload, "notifications read-all response");
  return { unreadCount: readNumber(record.unreadCount, "unreadCount", payload) };
}

export function parseNotificationSummary(payload: unknown): NotificationSummary {
  const record = requireRecord(payload, "notifications summary response");
  const badges = requireRecord(record.menuBadges, "menuBadges");
  if (typeof badges.inbox !== "boolean" || typeof badges.sentList !== "boolean") {
    throw createApiError("invalid-payload", "알림 요약 응답 형식이 올바르지 않습니다.", payload);
  }
  return { unreadCount: readNumber(record.unreadCount, "unreadCount", payload), menuBadges: { inbox: badges.inbox, sentList: badges.sentList } };
}

export function parseLegalSubmissionListResponse(payload: unknown): LegalSubmissionListResponse {
  const record = requireRecord(payload, "법무 목록 응답");
  return { items: readArray(record.items, "items", payload).map((item) => parseLegalSubmissionListItem(item, payload)), nextCursor: readNullableString(record.nextCursor, "nextCursor", payload) };
}

export function parseBackendDashboard(payload: unknown): BackendDashboard {
  const record = requireRecord(payload, "대시보드 응답");
  const role = readEnum(record.role, ["ADMIN", "MARKETING", "LEGAL"], "role", payload);
  const summary = parseDashboardSummary(record.summary, payload, role);
  const tasks = parseDashboardTasks(record.tasks, payload, role);
  return {
    role,
    asOf: readString(record.asOf, "asOf", payload),
    summary,
    tasks,
    recentReports: readArray(record.recentReports, "recentReports", payload).map((item) => {
      if (isRecord(item) && "productCategory" in item) return parseReviewListItem(item, payload);
      return parseLegalSubmissionListItem(item, payload);
    }),
  };
}

function parseDashboardSummary(value: unknown, parent: unknown, role: BackendDashboardRole): BackendDashboardSummary {
  const record = requireRecord(value, "summary");
  if (role === "MARKETING") {
    return {
      completedReviews: readNumber(record.completedReviews, "summary.completedReviews", parent),
      raReviews: readNumber(record.raReviews, "summary.raReviews", parent),
      legalSentReviews: readNumber(record.legalSentReviews, "summary.legalSentReviews", parent),
    };
  }
  return {
    receivedThisMonth: readNumber(record.receivedThisMonth, "summary.receivedThisMonth", parent),
    opinionSentThisMonth: readNumber(record.opinionSentThisMonth, "summary.opinionSentThisMonth", parent),
  };
}

function parseDashboardTasks(value: unknown, parent: unknown, role: BackendDashboardRole): BackendDashboardTasks {
  const record = requireRecord(value, "tasks");
  if (role === "MARKETING") {
    return {
      // 예전 서버에는 없을 수 있다. 없으면 '법무 검토 대기' 카드를 숨긴다
      ...(record.legalWaiting === undefined ? {} : { legalWaiting: readNumber(record.legalWaiting, "tasks.legalWaiting", parent) }),
      unsuitableToAct: readNumber(record.unsuitableToAct, "tasks.unsuitableToAct", parent),
      opinionToCheck: readNumber(record.opinionToCheck, "tasks.opinionToCheck", parent),
      suggestionToCheck: readNumber(record.suggestionToCheck, "tasks.suggestionToCheck", parent),
    };
  }
  return {
    pending: readNumber(record.pending, "tasks.pending", parent),
    inReview: readNumber(record.inReview, "tasks.inReview", parent),
    completedToday: readNumber(record.completedToday, "tasks.completedToday", parent),
  };
}

export function parseLegalSubmissionDetail(payload: unknown): LegalSubmissionDetail {
  const record = requireRecord(payload, "법무 상세 응답");
  return {
    submissionId: readString(record.submissionId, "submissionId", payload),
    recognitionNo: readNullableString(record.recognitionNo ?? null, "recognitionNo", payload),
    netWeight: readNullableString(record.netWeight ?? null, "netWeight", payload),
    shelfLife: readNullableString(record.shelfLife ?? null, "shelfLife", payload),
    reviewId: readString(record.reviewId, "reviewId", payload),
    title: readString(record.title, "title", payload),
    productCategory: readEnum(record.productCategory, ["HEALTH_FUNCTIONAL_FOOD", "GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"], "productCategory", payload),
    channel: readEnum(record.channel, ["DETAIL_PAGE", "SNS", "BANNER"], "channel", payload),
    mainIngredients: readStringArray(record.mainIngredients, "mainIngredients", payload),
    text: readString(record.text, "text", payload),
    attachments: parseReviewAttachments(record.attachments, payload),
    sender: record.sender === null ? null : parseAuthor(record.sender, payload),
    sentAt: readString(record.sentAt, "sentAt", payload),
    reportRunId: readString(record.reportRunId, "reportRunId", payload),
    stage: readEnum(record.stage, ["AI_SCREENING", "RA_RECHECK"], "stage", payload),
    decision: readEnum(record.decision, ["SUITABLE", "UNSUITABLE"], "decision", payload),
    report: parseReport(record.report, payload),
    previousReport: record.previousReport === null || record.previousReport === undefined ? null : parsePreviousReport(record.previousReport, payload),
    ruleCheck: record.ruleCheck === null || record.ruleCheck === undefined ? record.ruleCheck : parseRuleCheck(record.ruleCheck, payload),
    ruleDraft: record.ruleDraft === null || record.ruleDraft === undefined ? record.ruleDraft : parseRuleDraft(record.ruleDraft, payload),
    factEvidence: record.factEvidence === null || record.factEvidence === undefined ? record.factEvidence : parseFactEvidence(record.factEvidence, payload),
    legalStatus: readEnum(record.legalStatus, ["PENDING", "IN_REVIEW", "OPINION_SENT"], "legalStatus", payload),
    reviewer: record.reviewer === null ? null : parseAuthor(record.reviewer, payload),
    startedAt: readNullableString(record.startedAt, "startedAt", payload),
    decidedAt: readNullableString(record.decidedAt, "decidedAt", payload),
    reason: readNullableString(record.reason, "reason", payload),
    allowedActions: readEnumArray(record.allowedActions, ["START_LEGAL_REVIEW", "SEND_OPINION"], "allowedActions", payload),
  };
}

function parseFactEvidence(value: unknown, payload: unknown): FactEvidence {
  const record = requireRecord(value, "factEvidence");
  return {
    confirmed: record.confirmed === true,
    items: readArray(record.items, "factEvidence.items", payload).map((entry) => {
      const item = requireRecord(entry, "factEvidence.items[]");
      return {
        text: readString(item.text, "text", payload),
        registered: readString(item.registered, "registered", payload),
        needed: readString(item.needed, "needed", payload),
        evidence: readNullableString(item.evidence ?? null, "evidence", payload),
      };
    }),
  };
}

function parseRuleDraft(value: unknown, payload: unknown): NonNullable<LegalSubmissionDetail["ruleDraft"]> {
  const record = requireRecord(value, "ruleDraft");
  return { ruleId: readString(record.ruleId, "ruleDraft.ruleId", payload), code: readNullableString(record.code, "ruleDraft.code", payload), status: readString(record.status, "ruleDraft.status", payload) };
}
export function parseRuleCheck(value: unknown, payload: unknown): RuleCheck {
  const record = requireRecord(value, "사내 규칙 확인");
  return {
    status: readEnum(record.status, ["DONE", "FAILED"], "ruleCheck.status", payload),
    results: readArray(record.results, "ruleCheck.results", payload).map((item) => {
      const result = requireRecord(item, "ruleCheck.results[]");
      return {
        ruleId: readString(result.ruleId, "ruleId", payload),
        code: readString(result.code, "code", payload),
        rule: readString(result.rule, "rule", payload),
        lawRefs: readStringArray(result.lawRefs, "lawRefs", payload),
        hit: result.hit === true,
        matches: readArray(result.matches, "matches", payload).map((match) => {
          const found = requireRecord(match, "matches[]");
          return { phrase: readString(found.phrase, "phrase", payload), text: readString(found.text, "text", payload) };
        }),
      };
    }),
  };
}

export function parseReportVersions(payload: unknown): ReportVersions {
  const record = requireRecord(payload, "버전 이력 응답");
  return {
    reviewId: readString(record.reviewId, "reviewId", payload),
    title: readString(record.title, "title", payload),
    productCategory: readEnum(record.productCategory, ["HEALTH_FUNCTIONAL_FOOD", "GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"], "productCategory", payload),
    author: record.author === null ? null : parseAuthor(record.author, payload),
    latestVersion: readNullableNumber(record.latestVersion, "latestVersion", payload),
    items: readArray(record.items, "items", payload).map((value) => {
      const item = requireRecord(value, "items[]");
      return {
        ...parseReport(item, payload),
        createdAt: readNullableString(item.createdAt, "items[].createdAt", payload),
        legal: item.legal === null ? null : parseLegalInfo(item.legal, payload),
      };
    }),
  };
}

export function parseLegalActionResult(payload: unknown): LegalActionResult {
  const record = requireRecord(payload, "법무 검토 시작 응답");
  return {
    submissionId: readString(record.submissionId, "submissionId", payload),
    legalStatus: readEnum(record.legalStatus, ["PENDING", "IN_REVIEW", "OPINION_SENT"], "legalStatus", payload),
    reviewer: record.reviewer === null ? null : parseAuthor(record.reviewer, payload),
    startedAt: readNullableString(record.startedAt, "startedAt", payload),
    allowedActions: readEnumArray(record.allowedActions, ["SEND_OPINION"], "allowedActions", payload),
  };
}

export function parseLegalOpinionResult(payload: unknown): LegalOpinionResult {
  const record = requireRecord(payload, "법무 의견 응답");
  return {
    submissionId: readString(record.submissionId, "submissionId", payload),
    legalStatus: readEnum(record.legalStatus, ["OPINION_SENT"], "legalStatus", payload),
    reviewer: record.reviewer === null ? null : parseAuthor(record.reviewer, payload),
    decidedAt: readString(record.decidedAt, "decidedAt", payload),
    reason: readString(record.reason, "reason", payload),
    allowedActions: [],
  };
}

function parseReviewListItem(value: unknown, parent: unknown): ReviewListItem {
  const record = requireRecord(value, "검토 목록 항목");
  return {
    reviewId: readString(record.reviewId, "reviewId", parent),
    title: readString(record.title, "title", parent),
    version: readNullableNumber(record.version, "version", parent),
    productCategory: readEnum(record.productCategory, ["HEALTH_FUNCTIONAL_FOOD", "GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"], "productCategory", parent),
    author: record.author === null ? null : parseAuthor(record.author, parent),
    stage: readNullableEnum(record.stage, ["AI_SCREENING", "RA_SUGGEST", "RA_RECHECK", "LEGAL_REVIEW"], "stage", parent),
    decision: readNullableEnum(record.decision, ["SUITABLE", "UNSUITABLE"], "decision", parent),
    result: readNullableEnum(record.result, ["SUITABLE", "UNSUITABLE", "LEGAL_OPINION_SENT", "ENDED", "PUBLISHED", "CANCELED"], "result", parent),
    runStatus: readNullableEnum(record.runStatus, ["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"], "runStatus", parent),
    latestRunId: readNullableString(record.latestRunId, "latestRunId", parent),
    reportRunId: readNullableString(record.reportRunId, "reportRunId", parent),
    legalStatus: readNullableEnum(record.legalStatus, ["NOT_SENT", "PENDING", "IN_REVIEW", "OPINION_SENT"], "legalStatus", parent),
    submissionId: readNullableString(record.submissionId, "submissionId", parent),
    closeType: readNullableEnum(record.closeType, ["ENDED", "PUBLISHED", "CANCELED"], "closeType", parent),
    createdAt: readString(record.createdAt, "createdAt", parent),
    updatedAt: readString(record.updatedAt, "updatedAt", parent),
    sentAt: readNullableString(record.sentAt, "sentAt", parent),
    decidedAt: readNullableString(record.decidedAt, "decidedAt", parent),
    closedAt: readNullableString(record.closedAt, "closedAt", parent),
    allowedActions: readEnumArray(record.allowedActions, ["RUN_RA", "RETRY_RUN", "RECHECK_SUGGESTION", "DISMISS_SUGGESTION", "PUBLISH", "CANCEL", "START_LEGAL_REVIEW", "SEND_OPINION"], "allowedActions", parent),
  };
}

function parseLegalSubmissionListItem(value: unknown, parent: unknown): LegalSubmissionListItem {
  const record = requireRecord(value, "법무 목록 항목");
  return {
    submissionId: readString(record.submissionId, "submissionId", parent),
    reviewId: readString(record.reviewId, "reviewId", parent),
    title: record.title === null ? null : readString(record.title, "title", parent),
    version: readNullableNumber(record.version ?? null, "version", parent),
    reportRunId: readNullableString(record.reportRunId, "reportRunId", parent),
    stage: readNullableEnum(record.stage, ["AI_SCREENING", "RA_RECHECK"], "stage", parent),
    decision: readNullableEnum(record.decision, ["SUITABLE", "UNSUITABLE"], "decision", parent),
    needsLegalCheck: record.needsLegalCheck === true,
    ruleCodes: record.ruleCodes === undefined ? undefined : readStringArray(record.ruleCodes, "ruleCodes", parent),
    legalStatus: readEnum(record.legalStatus, ["PENDING", "IN_REVIEW", "OPINION_SENT"], "legalStatus", parent),
    reviewer: record.reviewer === null ? null : parseAuthor(record.reviewer, parent),
    sentAt: readString(record.sentAt, "sentAt", parent),
    decidedAt: readNullableString(record.decidedAt, "decidedAt", parent),
    allowedActions: readEnumArray(record.allowedActions, ["START_LEGAL_REVIEW", "SEND_OPINION"], "allowedActions", parent),
  };
}

export function parseBackendReviewDetail(payload: unknown): BackendReviewDetail {
  const record = requireRecord(payload, "검토 상세 응답");
  return {
    reviewId: readString(record.reviewId, "reviewId", payload),
    recognitionNo: readNullableString(record.recognitionNo ?? null, "recognitionNo", payload),
    netWeight: readNullableString(record.netWeight ?? null, "netWeight", payload),
    shelfLife: readNullableString(record.shelfLife ?? null, "shelfLife", payload),
    title: readString(record.title, "title", payload),
    productCategory: readEnum(record.productCategory, ["HEALTH_FUNCTIONAL_FOOD", "GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"], "productCategory", payload),
    channel: readEnum(record.channel, ["DETAIL_PAGE", "SNS", "BANNER"], "channel", payload),
    mainIngredients: readStringArray(record.mainIngredients, "mainIngredients", payload),
    text: readString(record.text, "text", payload),
    attachments: parseReviewAttachments(record.attachments, payload),
    author: record.author === null ? null : parseAuthor(record.author, payload),
    createdAt: readString(record.createdAt, "createdAt", payload),
    runStatus: readNullableEnum(record.runStatus, ["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"], "runStatus", payload),
    latestRunId: readNullableString(record.latestRunId, "latestRunId", payload),
    report: record.report === null ? null : parseReport(record.report, payload),
    previousReport: record.previousReport === null ? null : parsePreviousReport(record.previousReport, payload),
    suggestion: record.suggestion === null ? null : parseSuggestion(record.suggestion, payload),
    legal: record.legal === null ? null : parseLegalInfo(record.legal, payload),
    closeType: readNullableEnum(record.closeType, ["ENDED", "PUBLISHED", "CANCELED"], "closeType", payload),
    closedAt: readNullableString(record.closedAt, "closedAt", payload),
    allowedActions: readEnumArray(record.allowedActions, ["RUN_RA", "RETRY_RUN", "RECHECK_SUGGESTION", "DISMISS_SUGGESTION", "PUBLISH", "CANCEL", "START_LEGAL_REVIEW", "SEND_OPINION"], "allowedActions", payload),
    suggestionHistory: record.suggestionHistory === undefined ? [] : readArray(record.suggestionHistory, "suggestionHistory", payload).map((item) => parseSuggestionHistoryEntry(item, payload)),
    additionalProductInfo: parseProductInfo(record.additionalProductInfo, payload),
  };
}

const NEEDED_INFO_CODES: readonly NeededInfo[] = ["MAIN_INGREDIENT", "APPROVED_FUNCTION", "PRODUCT_FEATURE", "INTAKE_METHOD", "ORIGIN_MANUFACTURING"];

function parseSuggestionHistoryEntry(value: unknown, parent: unknown): SuggestionHistoryEntry {
  const record = requireRecord(value, "suggestionHistory[]");
  const error = record.error === null || record.error === undefined ? null : requireRecord(record.error, "suggestionHistory[].error");
  return {
    runId: readString(record.runId, "suggestionHistory[].runId", parent),
    runStatus: readEnum(record.runStatus, ["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"], "suggestionHistory[].runStatus", parent),
    emphasisPoints: record.emphasisPoints === undefined ? [] : readStringArray(record.emphasisPoints, "suggestionHistory[].emphasisPoints", parent),
    baseCopy: readNullableString(record.baseCopy ?? null, "suggestionHistory[].baseCopy", parent),
    skippedInfo: record.skippedInfo === undefined ? [] : readStringArray(record.skippedInfo, "suggestionHistory[].skippedInfo", parent).filter((code): code is NeededInfo => (NEEDED_INFO_CODES as readonly string[]).includes(code)),
    suggestion: record.suggestion === null || record.suggestion === undefined ? null : parseSuggestionResult(record.suggestion, parent),
    reply: record.reply === null || record.reply === undefined ? null : parseGuardrailReply(record.reply, parent),
    canRecheck: record.canRecheck === true,
    error: error ? {
      code: typeof error.code === "string" ? error.code : "UNKNOWN",
      message: typeof error.message === "string" && error.message ? error.message : "추천 문구를 만들지 못했습니다.",
      retryable: error.retryable === true,
    } : null,
    createdAt: readString(record.createdAt, "suggestionHistory[].createdAt", parent),
  };
}

function parseSuggestionResult(value: unknown, parent: unknown): SuggestionResult {
  const record = requireRecord(value, "suggestionHistory[].suggestion");
  const optionalArray = (item: unknown, field: string) => item === undefined ? [] : readArray(item, field, parent);
  return {
    outcome: readEnum(record.outcome, ["SUGGESTED", "NEEDS_INFO", "SUGGESTION_UNSAFE"], "suggestion.outcome", parent),
    reason: typeof record.reason === "string" ? record.reason : "",
    items: optionalArray(record.items, "suggestion.items").map((item) => {
      const entry = requireRecord(item, "suggestion.items[]");
      return { text: readString(entry.text, "suggestion.items[].text", parent), reason: typeof entry.reason === "string" ? entry.reason : "" };
    }),
    excluded: optionalArray(record.excluded, "suggestion.excluded").map((item) => ({ reason: readString(requireRecord(item, "suggestion.excluded[]").reason, "suggestion.excluded[].reason", parent) })),
    neededInfo: optionalArray(record.neededInfo, "suggestion.neededInfo").map((item) => {
      const entry = requireRecord(item, "suggestion.neededInfo[]");
      return {
        code: readEnum(entry.code, NEEDED_INFO_CODES, "suggestion.neededInfo[].code", parent),
        label: typeof entry.label === "string" ? entry.label : "",
        reason: typeof entry.reason === "string" ? entry.reason : "",
      };
    }),
  };
}

function parseGuardrailReply(value: unknown, parent: unknown): GuardrailReply {
  const record = requireRecord(value, "suggestionHistory[].reply");
  return {
    type: readEnum(record.type, ["REJECTED"], "reply.type", parent),
    reason: readEnum(record.reason, ["PRIVACY", "HARMFUL"], "reply.reason", parent),
    message: readString(record.message, "reply.message", parent),
  };
}

function parseProductInfo(value: unknown, parent: unknown): ProductInfo {
  if (value === undefined || value === null) return {};
  const record = requireRecord(value, "additionalProductInfo");
  const info: ProductInfo = {};
  for (const code of NEEDED_INFO_CODES) {
    const item = record[code];
    if (item === undefined || item === null) continue;
    info[code] = readNullableString(item, `additionalProductInfo.${code}`, parent) ?? undefined;
  }
  return info;
}

function parseReviewAttachments(value: unknown, parent: unknown): BackendReviewAttachment[] {
  if (value === undefined) return [];
  return readArray(value, "attachments", parent).map((item) => {
    const record = requireRecord(item, "attachments[]");
    return {
      attachmentId: readString(record.attachmentId, "attachments[].attachmentId", parent),
      filename: readString(record.filename, "attachments[].filename", parent),
      size: readNumber(record.size, "attachments[].size", parent),
    };
  });
}

function parseReport(value: unknown, parent: unknown): ReviewReport {
  const record = requireRecord(value, "report");
  return {
    runId: readString(record.runId, "report.runId", parent),
    stage: readEnum(record.stage, ["AI_SCREENING", "RA_RECHECK"], "report.stage", parent),
    version: readPositiveInteger(record.version, "report.version", parent),
    reviewedText: readString(record.reviewedText, "report.reviewedText", parent),
    decision: readEnum(record.decision, ["SUITABLE", "UNSUITABLE"], "report.decision", parent),
    summary: readString(record.summary, "report.summary", parent),
    improvementNote: readNullableString(record.improvementNote, "report.improvementNote", parent),
    findings: readArray(record.findings, "report.findings", parent).map((finding) => parseFinding(finding, parent)),
    legalCheckFlags: readArray(record.legalCheckFlags ?? [], "report.legalCheckFlags", parent).map((item) => {
      const flag = requireRecord(item, "report.legalCheckFlags[]");
      return { rule: readString(flag.rule, "report.legalCheckFlags[].rule", parent), message: readString(flag.message, "report.legalCheckFlags[].message", parent) };
    }),
  };
}

function parseFinding(value: unknown, parent: unknown): ReviewFinding {
  const record = requireRecord(value, "report.findings[]");
  return {
    sentenceId: readString(record.sentenceId, "sentenceId", parent),
    text: readString(record.text, "text", parent),
    decision: readEnum(record.decision, ["SUITABLE", "UNSUITABLE"], "decision", parent),
    rationale: readString(record.rationale, "rationale", parent),
    violationCode: readNullableString(record.violationCode, "violationCode", parent),
    sources: readArray(record.sources, "sources", parent).map((source) => parseSource(source, parent)),
    referenceCases: readArray(record.referenceCases, "referenceCases", parent).map((item) => parseReferenceCase(item, parent)),
    alternativeText: readNullableString(record.alternativeText, "alternativeText", parent),
    candidateAudit: parseOptionalCandidateAudit(record.candidateAudit,parent),
    evidencePaths: readArray(record.evidencePaths ?? [], "evidencePaths", parent).map((value) => {
      const path = requireRecord(value, "evidencePaths[]");
      return {
        originChunkId: readString(path.originChunkId, "originChunkId", parent),
        targetChunkId: readString(path.targetChunkId, "targetChunkId", parent),
        steps: readArray(path.steps, "steps", parent).map((value) => {
          const step = requireRecord(value, "steps[]");
          return { kind: readEnum(step.kind, ["SEARCH", "CHUNK", "RELATION", "VIOLATION_TYPE"], "kind", parent),
            id: readString(step.id, "id", parent), label: readString(step.label, "label", parent),
            fromId: readNullableString(step.fromId ?? null, "fromId", parent),
            toId: readNullableString(step.toId ?? null, "toId", parent),
            direction: readNullableEnum(step.direction ?? null, ["OUTGOING","INCOMING"] as const, "direction", parent),
            nodeType: readNullableEnum(step.nodeType ?? null, ["LEGAL_PROVISION","VIOLATION_TYPE","CHUNK"] as const, "nodeType", parent),
            code: readNullableString(step.code ?? null, "code", parent),
            ruleVersion: readNullableString(step.ruleVersion ?? null, "ruleVersion", parent) };
        }),
      };
    }),
  };
}

export function parseOptionalCandidateAudit(value: unknown, parent: unknown): CandidateAudit | null {
  if (value == null) return null;
  try {
    return parseCandidateAudit(value,parent);
  } catch {
    console.warn("candidate audit failed: invalid optional diagnostics; review result preserved");
    return null;
  }
}

function parseCandidateAudit(value: unknown, parent: unknown): CandidateAudit {
  const audit = requireRecord(value,"candidateAudit");
  const boolean = (value: unknown,field: string): boolean => {
    if (typeof value !== "boolean") throw createApiError("invalid-payload",`${field} 응답 형식이 올바르지 않습니다.`,parent);
    return value;
  };
  const counts = requireRecord(audit.reasonCounts,"candidateAudit.reasonCounts");
  return {
    totalRejected: readNumber(audit.totalRejected,"totalRejected",parent),
    truncated: boolean(audit.truncated,"truncated"),
    coverage: readEnum(audit.coverage,["RETRIEVED_AND_GRAPH_CANDIDATES"],"coverage",parent),
    reasonCounts: Object.fromEntries(Object.entries(counts).map(([key,value]) => [key,readNumber(value,key,parent)])),
    rejectedCandidates: readArray(audit.rejectedCandidates,"rejectedCandidates",parent).map((value): CandidateAudit["rejectedCandidates"][number] => {
      const c = requireRecord(value,"rejectedCandidate");
      const score = c.score;
      if (score !== null && (typeof score !== "number" || !Number.isFinite(score)))
        throw createApiError("invalid-payload","후보 점수가 올바르지 않습니다.",parent);
      return {
        chunkId: readString(c.chunkId,"chunkId",parent),
        target: readEnum(c.target,["LEGAL_PROVISION","REFERENCE_CASE"],"target",parent),
        stage: readEnum(c.stage,["LEGAL_GUARD","NARROWING","FINAL_SELECTION","GRAPH_EXPANSION","SOURCE_VERIFICATION"],"stage",parent),
        reasonCode: readEnum(c.reasonCode,["R012_CONDITION_NOT_MET","PRODUCT_CONFLICT","JUDGMENT_NARROWING","SELECTION_NOT_RETAINED",
          "DUPLICATE","CHUNK_NOT_FOUND","ORIGIN_NOT_SELECTED","OUT_OF_SCOPE","CHUNK_TYPE_FILTERED","DATE_POLICY_EXCLUDED","SOURCE_UNVERIFIABLE","GRAPH_CANDIDATE_ERROR"],"reasonCode",parent),
        source: readEnum(c.source,["original","judgment","graph"],"source",parent),
        requestId: readNullableString(c.requestId ?? null,"requestId",parent),
        rank: readNullableNumber(c.rank ?? null,"rank",parent), score,
        scoreType: readEnum(c.scoreType,["RETRIEVAL","RRF","INHERITED","NOT_SCORED"],"scoreType",parent),
        originChunkId: readNullableString(c.originChunkId ?? null,"originChunkId",parent),
        returned: boolean(c.returned,"returned"),
        title: readNullableString(c.title ?? null,"title",parent),
        label: readNullableString(c.label ?? null,"label",parent),
      };
    }),
  };
}

function parseSource(value: unknown, parent: unknown): ReviewSource {
  const record = requireRecord(value, "sources[]");
  return {
    title: readString(record.title, "sources[].title", parent),
    reference: readString(record.reference, "sources[].reference", parent),
    url: readNullableString(record.url, "sources[].url", parent),
    lawText: readNullableString(record.lawText, "sources[].lawText", parent),
    noticeNo: readNullableString(record.noticeNo, "sources[].noticeNo", parent),
    effectiveDate: readNullableString(record.effectiveDate, "sources[].effectiveDate", parent),
    conditions: Array.isArray(record.conditions) ? record.conditions.filter((v): v is string => typeof v === "string") : [],
    documentId: readNullableString(record.documentId ?? null, "sources[].documentId", parent),
    chunkId: readNullableString(record.chunkId ?? null, "sources[].chunkId", parent),
    evidenceId: readNullableString(record.evidenceId ?? null, "sources[].evidenceId", parent),
    sourcePage: readNullableNumber(record.sourcePage ?? null, "sources[].sourcePage", parent),
    sourceSpan: readNullableString(record.sourceSpan ?? null, "sources[].sourceSpan", parent),
    documentVersion: readNullableString(record.documentVersion ?? null, "sources[].documentVersion", parent),
    hierarchy: record.hierarchy == null ? null : parseEvidenceHierarchy(record.hierarchy, parent),
  };
}

function parseEvidenceHierarchy(value: unknown, parent: unknown): EvidenceHierarchy {
  const record = requireRecord(value, "hierarchy");
  const complete = record.complete;
  if (typeof complete !== "boolean") throw createApiError("invalid-payload", "hierarchy.complete 응답 형식이 올바르지 않습니다.", parent);
  const position = (value: unknown, key: string): number | string | null => {
    if (value == null) return null;
    return typeof value === "number" ? readPositiveInteger(value, key, parent) : readString(value, key, parent);
  };
  return {
    documentId: readString(record.documentId, "hierarchy.documentId", parent),
    targetChunkId: readString(record.targetChunkId, "hierarchy.targetChunkId", parent),
    complete,
    issues: readArray(record.issues, "hierarchy.issues", parent).map((v) => readString(v, "hierarchy.issue", parent)),
    nodes: readArray(record.nodes, "hierarchy.nodes", parent).map((value) => {
      const n = requireRecord(value, "hierarchy.node");
      return { id: readString(n.id, "node.id", parent),
        nodeType: readEnum(n.nodeType, ["DOCUMENT","ARTICLE","PARAGRAPH","ITEM","SUBITEM","APPENDIX","CHUNK"], "nodeType", parent),
        label: readString(n.label, "node.label", parent), documentId: readString(n.documentId, "node.documentId", parent),
        parentId: readNullableString(n.parentId ?? null, "parentId", parent),
        article: position(n.article, "article"), paragraph: position(n.paragraph, "paragraph"),
        item: position(n.item, "item"), subitem: position(n.subitem, "subitem"),
        sourcePage: readNullableNumber(n.sourcePage ?? null, "node.sourcePage", parent),
        sourceSpan: readNullableString(n.sourceSpan ?? null, "node.sourceSpan", parent),
        documentVersion: readNullableString(n.documentVersion ?? null, "node.documentVersion", parent) };
    }),
    edges: readArray(record.edges, "hierarchy.edges", parent).map((value) => {
      const e = requireRecord(value, "hierarchy.edge");
      return { type: readEnum(e.type, ["PARENT","BELONGS_TO_DOCUMENT"], "edge.type", parent),
        fromId: readString(e.fromId, "edge.fromId", parent), toId: readString(e.toId, "edge.toId", parent),
        direction: readEnum(e.direction, ["OUTGOING"], "edge.direction", parent),
        basis: readEnum(e.basis, ["CHUNK_METADATA"], "edge.basis", parent) };
    }),
  };
}

function parseReferenceCase(value: unknown, parent: unknown): ReferenceCase {
  const record = requireRecord(value, "referenceCases[]");
  return {
    title: readString(record.title, "referenceCases[].title", parent),
    summary: readString(record.summary, "referenceCases[].summary", parent),
    caseRef: readNullableString(record.caseRef, "referenceCases[].caseRef", parent),
    caseDate: readNullableString(record.caseDate, "referenceCases[].caseDate", parent),
    url: readNullableString(record.url, "referenceCases[].url", parent),
    sourcePage: readNullableNumber(record.sourcePage ?? null, "referenceCases[].sourcePage", parent),
  };
}

function parseAuthor(value: unknown, parent: unknown): ReviewAuthor {
  const record = requireRecord(value, "author");
  return { userId: readString(record.userId, "author.userId", parent), name: readString(record.name, "author.name", parent) };
}

function parsePreviousReport(value: unknown, parent: unknown): PreviousReport {
  const record = requireRecord(value, "previousReport");
  if (record.runId !== undefined) return parseReport(value, parent);
  return {
    version: readPositiveInteger(record.version, "previousReport.version", parent),
    decision: readEnum(record.decision, ["SUITABLE", "UNSUITABLE"], "previousReport.decision", parent),
    reviewedText: readString(record.reviewedText, "previousReport.reviewedText", parent),
  };
}

function parseSuggestion(value: unknown, parent: unknown): Suggestion {
  const record = requireRecord(value, "suggestion");
  return {
    runId: readString(record.runId, "suggestion.runId", parent),
    text: readString(record.text, "suggestion.text", parent),
    rationale: readString(record.rationale, "suggestion.rationale", parent),
    createdAt: readString(record.createdAt, "suggestion.createdAt", parent),
  };
}

function parseLegalInfo(value: unknown, parent: unknown): LegalInfo {
  const record = requireRecord(value, "legal");
  return {
    submissionId: readString(record.submissionId, "legal.submissionId", parent),
    legalStatus: readEnum(record.legalStatus, ["PENDING", "IN_REVIEW", "OPINION_SENT"], "legal.legalStatus", parent),
    reviewer: record.reviewer === null ? null : parseAuthor(record.reviewer, parent),
    sentAt: readString(record.sentAt, "legal.sentAt", parent),
    decidedAt: readNullableString(record.decidedAt, "legal.decidedAt", parent),
    reason: readNullableString(record.reason, "legal.reason", parent),
  };
}

function requireRecord(value: unknown, field: string): Record<string, unknown> {
  if (!isRecord(value)) throw createApiError("invalid-payload", `${field}은 객체여야 합니다.`, value);
  return value;
}

function readString(value: unknown, field: string, parent: unknown): string {
  if (typeof value !== "string" || value.length === 0) throw createApiError("invalid-payload", `${field} 응답 형식이 올바르지 않습니다.`, parent);
  return value;
}

function readNullableString(value: unknown, field: string, parent: unknown): string | null {
  if (value !== null && typeof value !== "string") throw createApiError("invalid-payload", `${field} 응답 형식이 올바르지 않습니다.`, parent);
  return value;
}

function readStringArray(value: unknown, field: string, parent: unknown): string[] {
  const array = readArray(value, field, parent);
  if (!array.every((item) => typeof item === "string")) throw createApiError("invalid-payload", `${field} 응답 형식이 올바르지 않습니다.`, parent);
  return array as string[];
}

function readArray(value: unknown, field: string, parent: unknown): unknown[] {
  if (!Array.isArray(value)) throw createApiError("invalid-payload", `${field} 응답 형식이 올바르지 않습니다.`, parent);
  return value;
}

function readNumber(value: unknown, field: string, parent: unknown): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 0) throw createApiError("invalid-payload", `${field} 응답 형식이 올바르지 않습니다.`, parent);
  return value;
}

function readPositiveInteger(value: unknown, field: string, parent: unknown): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 1) throw createApiError("invalid-payload", `${field} 응답 형식이 올바르지 않습니다.`, parent);
  return value;
}

function readNullableNumber(value: unknown, field: string, parent: unknown): number | null {
  if (value !== null && (typeof value !== "number" || !Number.isInteger(value) || value < 1)) throw createApiError("invalid-payload", `${field} 응답 형식이 올바르지 않습니다.`, parent);
  return value;
}

function readEnum<T extends string>(value: unknown, values: readonly T[], field: string, parent: unknown): T {
  if (typeof value !== "string" || !values.includes(value as T)) throw createApiError("invalid-payload", `${field} 응답 형식이 올바르지 않습니다.`, parent);
  return value as T;
}

function readNullableEnum<T extends string>(value: unknown, values: readonly T[], field: string, parent: unknown): T | null {
  return value === null ? null : readEnum(value, values, field, parent);
}

function readEnumArray<T extends string>(value: unknown, values: readonly T[], field: string, parent: unknown): T[] {
  return readArray(value, field, parent).map((item) => readEnum(item, values, field, parent));
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}
