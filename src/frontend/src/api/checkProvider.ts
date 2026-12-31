import { FixtureCheckProvider } from "./checkFixtureProvider";
import { createRestClient, getApiBaseUrl } from "./apiConfig";
import type { RestClient } from "./restClient";
import type { CheckDataProvider } from "../types/api";
import { RestReviewFlowApi, type ReviewFlowApi } from "./reviewFlowApi";
import { mapReviewFindingToDomain } from "./reviewFlowMappers";
import { pollReviewRun } from "./runPolling";
import type { BackendReviewDetail, ReviewChannel, ProductCategory, ReviewRun } from "./reviewFlowTypes";
import type {
  CheckDraftResult,
  CheckInput,
  CheckProgress,
  CheckResult,
  CheckStartResult,
  DataState,
  CheckRecommendationResult,
  MarketingWorkflowActionInput,
} from "../types/domain";
import type { ArtifactScenarioId } from "../fixtures/artifactScenarios";
import type { FixtureWorkflowStore } from "./fixtureWorkflowStore";
import { splitIngredients } from "../utils/ingredients";

const notConfiguredMessage = "검증된 광고 검사 API 연결이 설정되지 않았습니다.";

export class ApiCheckProvider implements CheckDataProvider {
  private readonly restClient: RestClient | null;
  public readonly reviewFlow: ReviewFlowApi | null;
  public readonly opensReviewReport: boolean;
  private lastReviewId: string | null = null;

  public constructor(restClient: RestClient | null = null, reviewFlow: ReviewFlowApi | null = null) {
    this.restClient = restClient;
    this.reviewFlow = reviewFlow;
    this.opensReviewReport = reviewFlow !== null;
  }

  public downloadAttachment(attachmentId: string): Promise<Blob> {
    if (!this.reviewFlow) return Promise.reject(new Error(notConfiguredMessage));
    return this.reviewFlow.downloadAttachment(attachmentId);
  }

  public getResult(checkId: string): Promise<DataState<CheckResult>> {
    return this.reviewFlow ? this.loadResult(checkId) : Promise.resolve(this.notConfigured(`getResult(${checkId})`));
  }

  public saveDraft(input: CheckInput): Promise<DataState<CheckDraftResult>> {
    void input;
    return Promise.resolve(this.notConfigured("saveDraft"));
  }

  public startCheck(input: CheckInput): Promise<DataState<CheckStartResult>> {
    if (!this.reviewFlow) return Promise.resolve(this.notConfigured("startCheck"));
    return Promise.all((input.attachmentFiles ?? []).map((file) => this.reviewFlow!.uploadAttachment(file))).then((uploads) => this.reviewFlow!.createReview(toCreateReviewInput(input, uploads.map((upload) => upload.attachmentId)))).then((accepted) => { this.lastReviewId = accepted.reviewId; return { status: "ready" as const, data: { checkId: accepted.reviewId, progressId: accepted.runId, reviewId: accepted.reviewId } }; }).catch((error) => ({ status: "error" as const, error: toProviderError(error) }));
  }

  public getProgress(checkId: string): Promise<DataState<CheckProgress>> {
    if (!this.reviewFlow) return Promise.resolve(this.notConfigured(`getProgress(${checkId})`));
    return this.reviewFlow.getReview(checkId).then(async (detail) => {
      const run = detail.latestRunId ? await this.reviewFlow!.getRun(detail.latestRunId) : null;
      return { status: "ready" as const, data: mapDetailToCheckProgress(detail, run) };
    }).catch((error) => ({ status: "error" as const, error: toProviderError(error) }));
  }

  public requestRecommendation(checkId: string): Promise<DataState<CheckRecommendationResult>> {
    if (!this.reviewFlow) return Promise.resolve(this.notConfigured(`requestRecommendation(${checkId})`));
    return this.reviewFlow.requestRecommendation(checkId).then(async (accepted) => {
      const run = await pollReviewRun(this.reviewFlow!.getRun.bind(this.reviewFlow), accepted.runId);
      if (run.runStatus === "FAILED") throw new Error(run.error?.message ?? "AI 추천 실행에 실패했습니다.");
      const detail = await this.reviewFlow!.getReview(checkId);
      const suggestion = detail.suggestion?.text;
      if (!suggestion) throw new Error("AI 추천 문구가 응답에 없습니다.");
      return { status: "ready" as const, data: { checkId, recommendations: [suggestion], selectedRecommendation: suggestion } };
    }).catch((error) => ({ status: "error", error: toProviderError(error) }));
  }

  public requestAdCheck(input: CheckInput, checkId?: string): Promise<DataState<CheckStartResult>> {
    void input;
    const reviewId = checkId ?? this.lastReviewId;
    if (!this.reviewFlow || !reviewId) return Promise.resolve(this.notConfigured("requestAdCheck"));
    return this.reviewFlow.getReview(reviewId).then(async (detail) => {
      if (!detail.suggestion?.runId) throw new Error("재검사할 추천 문구가 없습니다.");
      const accepted = await this.reviewFlow!.recheckSuggestion(reviewId, detail.suggestion.runId);
      return { status: "ready" as const, data: { checkId: accepted.reviewId, progressId: accepted.runId, reviewId: accepted.reviewId } };
    }).catch((error) => ({ status: "error", error: toProviderError(error) }));
  }

  public performMarketingAction(input: MarketingWorkflowActionInput): Promise<DataState<CheckResult>> {
    if (!this.reviewFlow) return Promise.resolve(this.notConfigured("performMarketingAction"));
    const operation = input.action === "request-legal-review"
      ? Promise.resolve()
      : this.reviewFlow.closeReview(input.reviewId, "CANCELED");
    return operation.then(() => this.loadResult(input.checkId)).then((result) => result).catch((error) => ({ status: "error", error: toProviderError(error) }));
  }

  private notConfigured<T>(operation: string): DataState<T> {
    return { status: "not-configured", message: `${operation}: ${notConfiguredMessage}` };
  }

  private async loadResult(reviewId: string): Promise<DataState<CheckResult>> {
    try {
      const detail = await this.reviewFlow!.getReview(reviewId);
      let run = detail.latestRunId ? await this.reviewFlow!.getRun(detail.latestRunId) : null;
      // 12/29: AI 추천은 검색 기록을 남기지 않아, 마지막 작업이 추천이면 추론 경로가 비었다. 보고서를 만든 심의(재심의 포함) 기록을 보여 준다
      if (run?.stage === "RA_SUGGEST" && detail.report?.runId && detail.report.runId !== run.runId) run = await this.reviewFlow!.getRun(detail.report.runId);
      return { status: "ready", data: mapDetailToCheckResult(detail, run) };
    }
    catch (error) { return { status: "error", error: toProviderError(error) }; }
  }
}

export function createCheckProvider(scenarioId: ArtifactScenarioId = "LG-1", useFixtures = import.meta.env.VITE_USE_FIXTURES === "true", store?: FixtureWorkflowStore): CheckDataProvider {
  return useFixtures
    ? new FixtureCheckProvider(scenarioId, store)
    : (() => { const restClient = createRestClient(); return new ApiCheckProvider(restClient, restClient ? new RestReviewFlowApi(restClient) : null); })();
}

export { FixtureCheckProvider } from "./checkFixtureProvider";

function toCreateReviewInput(input: CheckInput, attachmentIds: string[] = []) {
  return {
    title: input.title,
    productCategory: (input.productType === "health-functional-food" ? "HEALTH_FUNCTIONAL_FOOD" : input.productType === "children-preferred-food" ? "CHILDREN_PREFERRED_FOOD" : "GENERAL_FOOD") as ProductCategory,
    ...(input.productType === "health-functional-food" && input.recognitionNo?.trim() ? { recognitionNo: input.recognitionNo.trim() } : {}),
    ...(input.netWeight?.trim() ? { netWeight: input.netWeight.trim() } : {}),
    ...(input.shelfLife?.trim() ? { shelfLife: input.shelfLife.trim() } : {}),
    text: input.copy,
    channel: toReviewChannel(input.channel),
    mainIngredients: splitIngredients(input.ingredient),
    attachmentIds,
  };
}

function toReviewChannel(channel: string): ReviewChannel {
  if (channel === "SNS") return "SNS";
  if (channel === "BANNER" || channel === "배너") return "BANNER";
  return "DETAIL_PAGE";
}

function mapDetailToCheckResult(detail: BackendReviewDetail, run: ReviewRun | null): CheckResult {
  const baseUrl = getApiBaseUrl();
  const productType = detail.productCategory === "HEALTH_FUNCTIONAL_FOOD" ? "health-functional-food" : detail.productCategory === "CHILDREN_PREFERRED_FOOD" ? "children-preferred-food" : "general-food";
  const reportReady = Boolean(detail.report) && (!run || (run.stage !== "AI_SCREENING" && run.stage !== "RA_RECHECK") || detail.report?.runId === run.runId);
  const currentReport = reportReady ? detail.report : null;
  const findings = currentReport?.findings.map(mapReviewFindingToDomain) ?? [];
  const judgment = currentReport?.decision === "SUITABLE" ? "approved" as const : currentReport?.decision === "UNSUITABLE" ? "rejected" as const : undefined;
  return {
    id: detail.reviewId,
    reportVersion: currentReport?.version ?? null,
    runId: run?.runId ?? detail.latestRunId, // 마지막 작업이 AI 추천이면 loadResult가 고른 심의 기록
    authorName: detail.author?.name ?? null,
    allowedActions: detail.allowedActions,
    closeType: detail.closeType,
    runStatus: run?.runStatus ?? detail.runStatus,
    runError: run?.error ?? null,
    reportReady,
    title: detail.title,
    productType,
    recognitionNo: detail.recognitionNo ?? undefined,
    ingredient: detail.mainIngredients.join(", "),
    netWeight: detail.netWeight ?? undefined,
    shelfLife: detail.shelfLife ?? undefined,
    channel: detail.channel,
    copy: currentReport?.reviewedText ?? detail.reviewingText ?? detail.text,
    attachments: (detail.attachments ?? []).map((item) => ({
      id: item.attachmentId,
      name: item.filename,
      size: item.size,
      type: "",
      ...(baseUrl ? { downloadUrl: `${baseUrl}/attachments/${encodeURIComponent(item.attachmentId)}` } : {}),
    })),
    findings,
    reviewId: detail.reviewId,
    nextStep: detail.suggestion?.text ?? "검토 결과를 확인해 주세요.",
    marketingJudgment: judgment,
    recommendations: detail.suggestion ? [detail.suggestion.text] : [],
  };
}

function mapDetailToCheckProgress(detail: BackendReviewDetail, run: ReviewRun | null): CheckProgress {
  const runStatus = run?.runStatus ?? detail.runStatus;
  const error = run?.error ?? null;
  const runStage = run?.stage ?? detail.report?.stage ?? "AI_SCREENING";
  const runStepStatus = runStatus === "SUCCEEDED" ? "completed" : runStatus === "FAILED" ? "skipped" : runStatus === "QUEUED" || runStatus === "RUNNING" ? "in-progress" : "waiting";
  const legalStatus = detail.legal?.legalStatus;
  const legalStepStatus = legalStatus === "OPINION_SENT" ? "completed" : legalStatus ? "in-progress" : "waiting";
  const steps = [
    { id: "AI_SCREENING", label: "AI 검토", status: runStage === "AI_SCREENING" ? runStepStatus : detail.report ? "completed" : "waiting", owner: "AI", detail: runStage === "AI_SCREENING" ? runStatus ?? "대기" : "선행 검토" },
    { id: "RA_SUGGEST", label: "RA 추천", status: runStage === "RA_SUGGEST" ? runStepStatus : runStage === "RA_RECHECK" ? "completed" : "waiting", owner: "RA", detail: runStage === "RA_SUGGEST" ? runStatus ?? "대기" : "후속 검토" },
    { id: "RA_RECHECK", label: "RA 재검토", status: runStage === "RA_RECHECK" ? runStepStatus : "waiting", owner: "RA", detail: runStage === "RA_RECHECK" ? runStatus ?? "대기" : "후속 검토" },
    { id: "LEGAL_REVIEW", label: "법무 검토", status: legalStepStatus, owner: "법무", detail: legalStatus ?? "자동 접수 대기" },
  ] satisfies CheckProgress["steps"];
  const currentStep = legalStatus ? "LEGAL_REVIEW" : runStage;
  return {
    id: detail.reviewId,
    title: detail.title,
    currentStep,
    owner: legalStatus ? "법무" : runStage.startsWith("RA") ? "RA" : "AI",
    requestedAt: detail.createdAt,
    steps,
    history: [],
    runStatus,
    error,
  };
}

function toProviderError(error: unknown): { kind: "unknown"; message: string } {
  return { kind: "unknown", message: error instanceof Error ? error.message : "검토 요청에 실패했습니다." };
}

