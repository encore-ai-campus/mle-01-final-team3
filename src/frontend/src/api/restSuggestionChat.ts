// AI 추천 문구 창을 실제 백엔드에 연결한다. 순서는 docs/백엔드/AI추천문구_API_명세.md 1절을 따른다.
// 1. POST /reviews/{reviewId}/ra-runs → runId
// 2. GET /review-runs/{runId}를 2초 → 4초 → 5초 간격으로 조회해 끝날 때까지 기다림 (진행 단계와 만드는 중인 문구는 SSE로 따로 받음)
// 3. GET /reviews/{reviewId}의 suggestionHistory에서 같은 runId의 결과를 읽음
import { toApiError } from "./errors";
import { createMockSuggestionChat } from "./mockSuggestionChat";
import type { ReviewFlowApi, SuggestionRequestInput } from "./reviewFlowApi";
import type { SuggestionHistoryEntry } from "./reviewFlowTypes";
import type { RunEvent } from "./runEvents";
import { pollReviewRun, type PollReviewRunOptions } from "./runPolling";
import { SUGGEST_STEP_INDEX, emphasisLabel, type ChatRequest, type ChatResult, type ChatSendOptions, type Emphasis, type ProductInfo, type RestoredTurn, type SuggestionChatApi } from "./suggestionChat";

type SuggestionFlow = Pick<ReviewFlowApi, "requestSuggestion" | "getRun" | "getReview"> & Partial<Pick<ReviewFlowApi, "getRunEvents" | "streamRunEvents">>;

const STEP_POLL_MS = 1000;

type Watchers = Pick<ChatSendOptions, "onStep" | "onDraft" | "onCheck">;

/** 진행 기록(SUGGEST_*)을 받아 단계와 문구별 검사 상태를 알린다. 문구 내용은 검사를 통과한 것만 온다.
 * SSE(streamRunEvents)로 생기는 대로 받고, 연결할 수 없으면 1초마다 조회한다. 기록을 못 읽어도 추천은 계속 기다린다 */
function watchSteps(flow: SuggestionFlow, runId: string, signal: AbortSignal, { onStep, onDraft, onCheck }: Watchers): () => void {
  if (!onStep && !onDraft && !onCheck) return () => undefined;
  let stopped = false;
  let afterSeq = 0;
  let step = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let closeStream: (() => void) | undefined;
  const take = (event: RunEvent) => {
    if (stopped || event.seq <= afterSeq) return;
    afterSeq = event.seq;
    if (event.step === "SUGGEST_DRAFT") {
      const count = event.data?.count;
      if (typeof count === "number") onDraft?.(count);
      return;
    }
    const check = event.step === "SUGGEST_CHECKING" ? event.data : undefined;
    if (check && typeof check.current === "number" && (check.result === "CHECKING" || check.result === "PASSED" || check.result === "EXCLUDED")) onCheck?.({ current: check.current, result: check.result, ...(check.result === "PASSED" && typeof check.text === "string" ? { text: check.text } : {}) });
    const next = SUGGEST_STEP_INDEX[event.step] ?? 0;
    if (next > step) { step = next; onStep?.(step); }
  };
  const poll = () => {
    if (!flow.getRunEvents) return;
    const getEvents = flow.getRunEvents.bind(flow);
    const tick = async () => {
      try {
        const page = await getEvents(runId, afterSeq);
        page.items.forEach(take);
      } catch { /* 진행 표시만 멈춘다 */ }
      if (!stopped && !signal.aborted) timer = setTimeout(tick, STEP_POLL_MS);
    };
    void tick();
  };
  if (flow.streamRunEvents) closeStream = flow.streamRunEvents(runId, afterSeq, { onEvent: take, onEnd: () => undefined, onError: () => { if (!stopped) poll(); } });
  else poll();
  return () => { stopped = true; clearTimeout(timer); closeStream?.(); };
}

const failed = (code: string, message: string, retryable = true): ChatResult => ({ runStatus: "FAILED", error: { code, message, retryable } });

/** 추천 기록 한 건을 화면 결과로 바꾼다. 아직 실행 중이면 null. 새로고침 뒤 창을 되살릴 때도 쓴다. */
export function historyEntryToResult(entry: SuggestionHistoryEntry): ChatResult | null {
  if (entry.runStatus === "QUEUED" || entry.runStatus === "RUNNING") return null;
  const runId = entry.runId;
  if (entry.runStatus === "FAILED") return { ...failed(entry.error?.code ?? "UNKNOWN", entry.error?.message ?? "추천 문구를 만들지 못했습니다.", true), runId };
  if (entry.reply) return { runStatus: "SUCCEEDED", reply: entry.reply, runId };
  if (entry.suggestion) return { runStatus: "SUCCEEDED", suggestion: entry.suggestion, runId };
  return { ...failed("EMPTY_RESULT", "추천 결과가 비어 있습니다. 다시 요청해 주세요."), runId };
}

const emphasisByLabel = new Map((Object.entries(emphasisLabel) as [Emphasis, string][]).map(([code, label]) => [label, code]));

/** 추천 기록 → 창에 되살릴 대화. 제품 정보는 기록에 없으므로 지금 저장된 값을 쓴다. */
export function toRestoredTurns(history: SuggestionHistoryEntry[], productInfo: ProductInfo): RestoredTurn[] {
  return history.map((entry) => ({
    runId: entry.runId,
    request: { emphasis: entry.emphasisPoints.flatMap((label) => emphasisByLabel.get(label) ?? []), baseCopy: entry.baseCopy, productInfo, skipped: entry.skippedInfo ?? [] },
    result: historyEntryToResult(entry),
    canRecheck: entry.canRecheck,
  }));
}

/** 화면 요청 → 백엔드 본문. 빈 제품 정보는 보내지 않고, 값을 입력한 정보는 뺀 정보에서 지운다. */
export function toSuggestionRequestInput(request: ChatRequest): SuggestionRequestInput {
  const info: ProductInfo = {};
  for (const [code, value] of Object.entries(request.productInfo) as [keyof ProductInfo, string | undefined][]) {
    if (value?.trim()) info[code] = value.trim();
  }
  return {
    emphasisPoints: request.emphasis.map((item) => emphasisLabel[item]),
    baseCopy: request.baseCopy?.trim() ? request.baseCopy.trim() : null,
    additionalProductInfo: info,
    skippedInfo: [...new Set(request.skipped ?? [])].filter((code) => !info[code]),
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
  /** 실행이 끝날 때까지 기다린 뒤 추천 기록에서 결과를 읽는다. 창을 닫아도 서버의 실행은 계속된다. */
  const waitResult = async (runId: string, { signal, onStep, onDraft, onCheck }: ChatSendOptions): Promise<ChatResult> => {
    const stopSteps = watchSteps(flow, runId, signal, { onStep, onDraft, onCheck });
    const run = await pollReviewRun((id) => flow.getRun(id), runId, { ...polling, signal }).finally(stopSteps);
    const detail = await flow.getReview(reviewId);
    const entry = detail.suggestionHistory?.find((item) => item.runId === runId);
    const result = entry ? historyEntryToResult(entry) : null;
    if (result) return result;
    if (run.runStatus === "FAILED") return { ...failed(run.error?.code ?? "RUN_FAILED", run.error?.message ?? "추천 문구를 만들지 못했습니다.", true), runId };
    return { ...failed("RESULT_NOT_FOUND", "추천 결과를 불러오지 못했습니다. 보고서를 새로고침해 주세요."), runId };
  };
  const guarded = async (signal: AbortSignal, work: () => Promise<ChatResult>): Promise<ChatResult> => {
    try {
      return await work();
    } catch (error) {
      if (signal.aborted || isAbort(error)) throw error;
      return requestError(error);
    }
  };
  return {
    send: (request, options) => guarded(options.signal, async () => waitResult((await flow.requestSuggestion(reviewId, toSuggestionRequestInput(request))).runId, options)),
    resume: (runId, options) => guarded(options.signal, () => waitResult(runId, options)),
  };
}

/** 실제 백엔드에 연결돼 있으면 서버로, 아니면(가짜 데이터 모드) 가짜 응답으로 추천받는다. */
export function createSuggestionChatApi(flow: SuggestionFlow | undefined | null, reviewId: string): SuggestionChatApi {
  return flow ? createRestSuggestionChat(flow, reviewId) : createMockSuggestionChat();
}
