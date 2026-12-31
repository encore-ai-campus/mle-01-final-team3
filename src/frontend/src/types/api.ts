import type {
  Account,
  CheckDraftResult,
  CheckInput,
  CheckProgress,
  CheckResult,
  CheckStartResult,
  CheckRecommendationResult,
  DashboardSummary,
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
  MarketingWorkflowActionInput,
} from "./domain";
import type { RestClient } from "../api/restClient";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import type { AuthApi } from "../auth/authApi";
import type { AdminUsersApi } from "../api/adminUsersApi";
import type { LibraryApi } from "../api/libraryApi";
import type { AllowedAction, ProductCategory, ReviewListItem, ReviewStage } from "../api/reviewFlowTypes";

export interface ReviewQuery {
  view?: "ALL" | "SENT";
  search?: string;
  aiJudgment?: string;
  processingStatus?: string;
  assignee?: string;
  processingDate?: string;
  cursor?: string;
  limit?: number;
  productCategory?: ProductCategory;
  stage?: ReviewStage;
  result?: ReviewListItem["result"];
  action?: AllowedAction;
}

export interface ApiContract {
  getDashboard?: () => Promise<unknown>;
  listReviews?: (query: ReviewQuery) => Promise<unknown>;
  getReviewDetail?: (reviewId: string) => Promise<unknown>;
  submitDecision?: (input: DecisionInput) => Promise<unknown>;
  getAccount?: () => Promise<unknown>;
  updatePassword?: (input: PasswordUpdateInput) => Promise<unknown>;
  listNotifications?: () => Promise<unknown>;
  markNotificationsRead?: () => Promise<unknown>;
  listEmployees?: (search?: string) => Promise<unknown>;
  getEmployee?: (employeeId: string) => Promise<unknown>;
  createEmployee?: (input: EmployeeInput) => Promise<unknown>;
  updateEmployee?: (employeeId: string, input: EmployeeInput) => Promise<unknown>;
  deleteEmployee?: (employeeId: string) => Promise<unknown>;
  getReviewReport?: (reviewId: string, stage: ReviewReportStage) => Promise<unknown>;
  updateReview?: (reviewId: string, input: ReviewUpdateInput) => Promise<unknown>;
  performReviewAction?: (input: ReviewWorkflowActionInput) => Promise<unknown>;
}

export interface ApiProviderOptions {
  contract?: ApiContract;
  restClient?: RestClient | null;
  reviewFlow?: ReviewFlowApi | null;
  authApi?: AuthApi | null;
  adminUsers?: AdminUsersApi | null;
  library?: LibraryApi | null;
}

export interface DataProvider {
  reviewFlow?: ReviewFlowApi;
  adminUsers?: AdminUsersApi;
  /** 자료실 (법무만) */
  library?: LibraryApi;
  getDashboard(): Promise<import("./domain").DataState<DashboardSummary>>;
  listReviews(query: ReviewQuery): Promise<import("./domain").DataState<ReviewTask[]>>;
  getReviewDetail(reviewId: string): Promise<import("./domain").DataState<ReviewDetail>>;
  submitDecision(input: DecisionInput): Promise<import("./domain").DataState<ReviewDetail>>;
  getAccount(): Promise<import("./domain").DataState<Account>>;
  updatePassword(
    input: PasswordUpdateInput,
  ): Promise<import("./domain").DataState<PasswordUpdateResult>>;
  listNotifications(recentOnly?: boolean): Promise<import("./domain").DataState<NotificationFeed>>;
  markNotificationsRead(recentOnly?: boolean): Promise<import("./domain").DataState<NotificationFeed>>;
  /** [알림 비우기] 내 알림 전부 삭제 (12/31). 없으면 버튼을 숨긴다 */
  clearNotifications?(): Promise<import("./domain").DataState<NotificationFeed>>;
  listEmployees(search?: string): Promise<import("./domain").DataState<Employee[]>>;
  getEmployee(employeeId: string): Promise<import("./domain").DataState<Employee>>;
  createEmployee(input: EmployeeInput): Promise<import("./domain").DataState<Employee>>;
  updateEmployee(employeeId: string, input: EmployeeInput): Promise<import("./domain").DataState<Employee>>;
  deleteEmployee(employeeId: string): Promise<import("./domain").DataState<EmployeeDeleteResult>>;
  getReviewReport(reviewId: string, stage: ReviewReportStage): Promise<import("./domain").DataState<ReviewReport>>;
  updateReview(reviewId: string, input: ReviewUpdateInput): Promise<import("./domain").DataState<ReviewTask>>;
  performReviewAction(input: ReviewWorkflowActionInput): Promise<import("./domain").DataState<ReviewDetail>>;
}

export interface CheckDataProvider {
  /** 실제 API 모드: 심의 결과가 나오면 검토함 보고서(/reviews/{id}) 화면으로 바로 이동한다 (시안 M-15) */
  readonly opensReviewReport?: boolean;
  readonly reviewFlow?: import("../api/reviewFlowApi").ReviewFlowApi | null;
  downloadAttachment?(attachmentId: string): Promise<Blob>;
  getResult(checkId: string): Promise<import("./domain").DataState<CheckResult>>;
  saveDraft(input: CheckInput): Promise<import("./domain").DataState<CheckDraftResult>>;
  startCheck(input: CheckInput): Promise<import("./domain").DataState<CheckStartResult>>;
  getProgress(checkId: string): Promise<import("./domain").DataState<CheckProgress>>;
  requestRecommendation(checkId: string): Promise<import("./domain").DataState<CheckRecommendationResult>>;
  requestAdCheck(input: CheckInput, checkId?: string): Promise<import("./domain").DataState<CheckStartResult>>;
  performMarketingAction(input: MarketingWorkflowActionInput): Promise<import("./domain").DataState<CheckResult>>;
}
