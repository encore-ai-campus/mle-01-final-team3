import type { AllowedAction, CandidateAudit, EvidenceHierarchy, EvidencePath, LegalInfo, PreviousReport, ReviewReport as BackendReviewReport, Suggestion, SuggestionHistoryEntry } from "../api/reviewFlowTypes";
import type { ProductInfo } from "../api/suggestionChat";

export type UserRole = "admin" | "reviewer" | "viewer";
export type Department = "legal" | "marketing" | "quality" | "unknown";
export type ReviewJudgment = "pending" | "approved" | "rejected" | "hold";
export type ReviewStatus = "waiting" | "in-progress" | "completed" | "first-review-completed" | "second-review-completed" | "legal-review" | "marketing-completed-approved" | "marketing-completed-rejected" | "legal-pending" | "legal-in-progress" | "legal-opinion-sent" | "legal-completed-approved" | "legal-completed-rejected" | "legal-completed-needs-revision" | "legal-completed-continuable" | "marketing-cancelled";
export type ReviewReportStage = "first-review" | "second-review" | "legal-review" | "completed" | "marketing" | "legal";
export type ReviewWorkflowRole = "legal" | "marketing" | "unknown";
export type ReviewWorkflowAction = "request-second-review" | "request-legal-review" | "approve-legal" | "reject-legal" | "delete-review" | "start-legal-review" | "complete-legal-approved" | "complete-legal-rejected" | "complete-legal-needs-revision" | "complete-legal-continuable" | "cancel-review" | "close-review";
export type MarketingWorkflowAction = "request-legal-review" | "cancel-review";
export type EmployeeDepartment = "marketing" | "legal";
export type EmployeeStatus = "active" | "inactive";

export interface ReviewTask {
  id: string;
  title: string;
  advertiser: string;
  author: string;
  category: string;
  submittedAt: string;
  sentAt: string;
  status: ReviewStatus;
  judgment: ReviewJudgment;
  assignee: string | null;
  processedAt: string | null;
  ownerId: string | null;
  copy?: string;
  hasSecondReview?: boolean;
  version?: number | null;
  stage?: string | null;
  legalStatus?: string | null;
  /** 마케팅이 닫은 방식: 게시 완료 · 종료 · 취소 */
  closeType?: "ENDED" | "PUBLISHED" | "CANCELED" | null;
  latestRunId?: string | null;
  reportRunId?: string | null;
  submissionId?: string | null;
  allowedActions?: AllowedAction[];
}

export interface ReviewUpdateInput {
  title: string;
  category: string;
  copy: string;
}

export interface ReviewWorkflowActionInput {
  reviewId: string;
  action: ReviewWorkflowAction;
  role?: ReviewWorkflowRole;
  legalOpinion?: string;
}

export interface MarketingWorkflowActionInput {
  checkId: string;
  reviewId: string;
  action: MarketingWorkflowAction;
}

export interface ReviewDetail extends ReviewTask {
  recognitionNo?: string | null;
  /** 실제 내용량 (예: 400g). 없으면 null */
  netWeight?: string | null;
  /** 실제 소비기한 (예: 제조일로부터 6개월). 없으면 null */
  shelfLife?: string | null;
  copy: string;
  attachments: string[];
  attachmentFiles?: { id: string; name: string; size: number }[];
  findings?: CheckFinding[];
  evidencePath?: string[];
  canDecide: boolean;
  readOnlyReason: string | null;
  decisionReason: string | null;
  legalOpinion?: string | null;
  pdfUrl: string | null;
  report?: ReviewReport;
  channel?: string;
  mainIngredients?: string[];
  runStatus?: string | null;
  suggestion?: Suggestion | null;
  suggestionHistory?: SuggestionHistoryEntry[];
  additionalProductInfo?: ProductInfo;
  legal?: LegalInfo | null;
  backendReport?: BackendReviewReport | null;
  previousBackendReport?: PreviousReport | null;
  closeType?: "ENDED" | "PUBLISHED" | "CANCELED" | null;
}

export interface ReviewReferenceDocument {
  id: string;
  label: string;
  stage: ReviewReportStage;
}

export interface ReviewReportSection {
  label: string;
  value: string;
}

export interface ReviewReport {
  stage: ReviewReportStage;
  title: string;
  summary: string;
  sections: ReviewReportSection[];
  references: ReviewReferenceDocument[];
  version?: number;
  decision?: "SUITABLE" | "UNSUITABLE";
  reviewedText?: string;
  improvementNote?: string | null;
  findings?: CheckFinding[];
}

export interface DashboardSummary {
  role: "ADMIN" | "MARKETING" | "LEGAL";
  asOf: string;
  metrics: DashboardMetric[];
  tasks: DashboardTask[];
  recentReports: DashboardRecentReport[];
}

export interface DashboardMetric {
  id: string;
  label: string;
  value: number | string;
}

export interface DashboardTask {
  id: string;
  label: string;
  count: number;
  path: string;
  /** 카드 아래 한 줄 설명 */
  description?: string;
  /** 카드 색: info 파랑 · danger 분홍 · warning 노랑 · success 초록 */
  tone?: "info" | "danger" | "warning" | "success";
}

export interface DashboardRecentReport {
  id: string;
  title: string;
  author: string;
  status: ReviewStatus;
  judgment: ReviewJudgment;
  processedAt: string | null;
  submittedAt?: string | null;
  detailPath: string;
  /** 마케팅 최근 결과에만 있다 */
  category?: string;
  version?: number | null;
  legalStatus?: "NOT_SENT" | "PENDING" | "IN_REVIEW" | "OPINION_SENT" | null;
}

export interface Notification {
  id: string;
  /** 백엔드 알림 종류 (SUBMISSION_RECEIVED 등). 알림 패널 탭을 나눌 때 쓴다. 가짜 데이터에는 없을 수 있다 */
  type?: string;
  title: string;
  message: string;
  createdAt: string;
  read: boolean;
  targetPath?: string | null;
}

export interface NotificationFeed {
  notifications: Notification[];
  scenarioId?: string;
}

export interface Account {
  userId: string;
  name: string;
  email: string;
  department: Department;
  role: UserRole;
  needsPasswordChange: boolean;
}

export interface DecisionInput {
  reviewId: string;
  decision: "approved" | "rejected";
  reason?: string;
}

export interface PasswordUpdateInput {
  currentPassword: string;
  newPassword: string;
  confirmation: string;
}

export interface PasswordUpdateResult {
  account: Account;
  message: string;
}

export type CheckProductType = "" | "general-food" | "health-functional-food" | "children-preferred-food";
export type CheckFindingSeverity = "violation-suspected" | "ambiguous" | "safe";
export type CheckProgressStatus = "completed" | "in-progress" | "skipped" | "waiting";

export interface CheckInput {
  title: string;
  productType: CheckProductType;
  recognitionNo?: string;
  ingredient: string;
  /** 실제 내용량 (선택, 예: 400g) */
  netWeight?: string;
  /** 실제 소비기한 (선택, 예: 제조일로부터 6개월) */
  shelfLife?: string;
  channel: string;
  copy: string;
  attachments: CheckAttachment[];
  attachmentFiles?: File[];
}

export interface CheckAttachment {
  id: string;
  name: string;
  size: number;
  type: string;
  downloadUrl?: string;
}

export interface EvidenceReference {
  hierarchy?: EvidenceHierarchy | null;
  label: string;
  source: string;
  href: string | null;
  lawText?: string | null;
  noticeNo?: string | null;
  effectiveDate?: string | null;
  conditions?: string[];
  documentId?: string | null;
  chunkId?: string | null;
  evidenceId?: string | null;
  sourcePage?: number | null;
  sourceSpan?: string | null;
  documentVersion?: string | null;
}

export interface CheckFinding {
  candidateAudit?: CandidateAudit | null;
  evidencePaths?: EvidencePath[];
  id: string;
  severity: CheckFindingSeverity;
  phrase: string;
  reason: string;
  allowedCopy: string | null;
  evidence: EvidenceReference[];
  alternatives: string[];
  violationCode?: string | null;
  referenceCases?: Array<{ title: string; summary: string; caseRef: string | null; caseDate: string | null; url: string | null; sourcePage?: number | null }>;
  alternativeText?: string | null;
}

export interface CheckResult extends CheckInput {
  id: string;
  reportVersion?: number | null;
  runId?: string | null;
  authorName?: string | null;
  allowedActions?: AllowedAction[];
  closeType?: "ENDED" | "PUBLISHED" | "CANCELED" | null;
    runStatus?: "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED" | null;
    runError?: { code: string; message: string; retryable: boolean } | null;
    reportReady?: boolean;
  findings: CheckFinding[];
  reviewId: string | null;
  nextStep: string;
  reviewJudgments?: {
    first: "approved" | "rejected";
    second: "approved" | "rejected";
  };
  marketingJudgment?: "approved" | "rejected";
  recommendations?: string[];
}

export interface CheckStartResult {
  checkId: string;
  progressId: string;
  reviewId?: string;
}

export interface CheckRecommendationResult {
  checkId: string;
  recommendations: string[];
  selectedRecommendation: string;
}

export interface CheckDraftResult {
  draftId: string;
}

export interface CheckProgressStep {
  id: string;
  label: string;
  status: CheckProgressStatus;
  owner: string;
  detail: string;
}

export interface CheckProgressHistoryItem {
  id: string;
  actor: string;
  action: string;
  createdAt: string;
}

export interface CheckProgress {
  id: string;
  title: string;
  currentStep: string;
  owner: string;
  requestedAt: string;
  steps: CheckProgressStep[];
  history: CheckProgressHistoryItem[];
  runStatus?: "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED" | null;
  error?: { code: string; message: string; retryable: boolean } | null;
}

export interface Employee {
  id: string;
  name: string;
  department: EmployeeDepartment;
  email: string;
  phone: string;
  status: EmployeeStatus;
}

export interface EmployeeInput {
  name: string;
  department: EmployeeDepartment;
  email: string;
  phone: string;
  password?: string;
  status?: EmployeeStatus;
}

export interface EmployeeDeleteResult {
  employeeId: string;
}

export type DataState<T> =
  | { status: "loading" }
  | { status: "ready"; data: T }
  | { status: "empty"; message: string }
  | { status: "error"; error: import("../api/errors").ApiError }
  | { status: "not-configured"; message: string };
