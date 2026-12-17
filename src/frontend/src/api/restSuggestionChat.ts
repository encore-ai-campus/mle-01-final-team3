// AI 추천 문구 창을 실제 백엔드에 연결한다. 순서는 docs/AI추천문구_API_명세.md 1절을 따른다.
// 1. POST /reviews/{reviewId}/ra-runs → runId
// 2. GET /review-runs/{runId}를 2초 → 4초 → 5초 간격으로 조회해 끝날 때까지 기다림
// 3. GET /reviews/{reviewId}의 suggestionHistory에서 같은 runId의 결과를 읽음
import { toApiError } from "./errors";
import { createMockSuggestionChat } from "./mockSuggestionChat";
import type { ReviewFlowApi, SuggestionRequestInput } from "./reviewFlowApi";
import type { SuggestionHistoryEntry } from "./reviewFlowTypes";
import { pollReviewRun, type PollReviewRunOptions } from "./runPolling";
import { emphasisLabel, type ChatRequest, type ChatResult, type ProductInfo, type SuggestionChatApi } from "./suggestionChat";

type SuggestionFlow = Pick<ReviewFlowApi, "requestSuggestion" | "getRun" | "getReview">;

const failed = (code: string, message: string, retryable = true): ChatResult => ({ runStatus: "FAILED", error: { code, message, retryable } });

/** 추천 기록 한 건을 화면 결과로 바꾼다. 아직 실행 중이면 null. 새로고침 뒤 창을 되살릴 때도 쓴다. */
export function historyEntryToResult(entry: SuggestionHistoryEntry): ChatResult | null {
  if (entry.runStatus === "QUEUED" || entry.runStatus === "RUNNING") return null;
  if (entry.runStatus === "FAILED") return failed(entry.error?.code ?? "UNKNOWN", entry.error?.message ?? "추천 문구를 만들지 못했습니다.", true);
  if (entry.reply) return { runStatus: "SUCCEEDED", reply: entry.reply };
  if (entry.suggestion) return { runStatus: "SUCCEEDED", suggestion: entry.suggestion };
  return failed("EMPTY_RESULT", "추천 결과가 비어 있습니다. 다시 요청해 주세요.");
}

/** 화면 요청 → 백엔드 본문. 빈 제품 정보는 보내지 않는다. */
export function toSuggestionRequestInput(request: ChatRequest): SuggestionRequestInput {
  const info: ProductInfo = {};
  for (const [code, value] of Object.entries(request.productInfo) as [keyof ProductInfo, string | undefined][]) {
    if (value?.trim()) info[code] = value.trim();
  }
  return {
    emphasisPoints: request.emphasis.map((item) => emphasisLabel[item]),
    baseCopy: request.baseCopy?.trim() ? request.baseCopy.trim() : null,
    additionalProductInfo: info,
  };
}

const isAbort = (error: unknown) => error instanceof Error ? error.name === "AbortError" : (error as { name?: string } | null)?.name === "AbortError";

function requestError(error: unknown): ChatResult {
  const apiError = toApiError(error);
  if (apiError.statusCode === 409) return failed(apiError.code ?? "STATE_CONFLICT", "이전 추천 요청을 아직 처리하고 있거나, 지금은 추천을 요청할 수 없는 상태입니다. 잠시 후 다시 시도해 주세요.");
  if (apiError.statusCode === 403) return failed(apiError.code ?? "FORBIDDEN", "보고서 작성자만 AI 추천을 요청할 수 있습니다.", false);
  if (apiError.statusCode === 422) return failed(apiError.code ?? "VALIDATION_ERROR", apiError.message || "입력한 내용을 확인해 주세요.", false);
  if (apiError.kind === "network") return failed("NETWORK_ERROR", "서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.");
  return failed(apiError.code ?? "REQUEST_FAILED", apiError.message || "요청을 처리하지 못했습니다.", apiError.retryable ?? true);
}

export function createRestSuggestionChat(flow: SuggestionFlow, reviewId: string, polling: Omit<PollReviewRunOptions, "signal"> = {}): SuggestionChatApi {
  return {
    async send(request, { signal }) {
      try {
        const accepted = await flow.requestSuggestion(reviewId, toSuggestionRequestInput(request));
        // 중지해도 서버의 추천 실행은 끝까지 진행되고, 결과는 추천 기록에 남는다
        const run = await pollReviewRun((runId) => flow.getRun(runId), accepted.runId, { ...polling, signal });
        const detail = await flow.getReview(reviewId);
        const entry = detail.suggestionHistory?.find((item) => item.runId === accepted.runId);
        const result = entry ? historyEntryToResult(entry) : null;
        if (result) return result;
        if (run.runStatus === "FAILED") return failed(run.error?.code ?? "RUN_FAILED", run.error?.message ?? "추천 문구를 만들지 못했습니다.", true);
        return failed("RESULT_NOT_FOUND", "추천 결과를 불러오지 못했습니다. 보고서를 새로고침해 주세요.");
      } catch (error) {
        if (signal.aborted || isAbort(error)) throw error;
        return requestError(error);
      }
    },
  };
}

/** 실제 백엔드에 연결돼 있으면 서버로, 아니면(가짜 데이터 모드) 가짜 응답으로 추천받는다. */
export function createSuggestionChatApi(flow: SuggestionFlow | undefined | null, reviewId: string): SuggestionChatApi {
  return flow ? createRestSuggestionChat(flow, reviewId) : createMockSuggestionChat();
}
