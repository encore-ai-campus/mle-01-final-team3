import { describe, expect, it, vi } from "vitest";
import { createApiError } from "./errors";
import { createRestSuggestionChat, historyEntryToResult, toSuggestionRequestInput } from "./restSuggestionChat";
import type { BackendReviewDetail, ReviewRun, SuggestionHistoryEntry } from "./reviewFlowTypes";

const run = (runStatus: ReviewRun["runStatus"], error: ReviewRun["error"] = null): ReviewRun => ({
  reviewId: "revw_001", runId: "run_004", stage: "RA_SUGGEST", runStatus, attempt: 1,
  updatedAt: "2026-12-17T14:00:00+09:00", startedAt: null, finishedAt: null, error,
});
const entry = (patch: Partial<SuggestionHistoryEntry>): SuggestionHistoryEntry => ({
  runId: "run_004", runStatus: "SUCCEEDED", emphasisPoints: ["원재료"], baseCopy: null, suggestion: null, reply: null,
  canRecheck: false, error: null, createdAt: "2026-12-17T14:00:00+09:00", ...patch,
});
const detail = (history: SuggestionHistoryEntry[]) => ({ suggestionHistory: history }) as unknown as BackendReviewDetail;
const suggested = { outcome: "SUGGESTED" as const, reason: "표현을 완화했습니다.", items: [{ text: "여주로 만든 여주즙", reason: "효능 표현 삭제" }], excluded: [], neededInfo: [] };
const noWait = { wait: () => Promise.resolve(), delays: [0] };
const request = { emphasis: ["INGREDIENT" as const, "TASTE" as const], baseCopy: "  바탕 문구  ", productInfo: { MAIN_INGREDIENT: " 여주 ", PRODUCT_FEATURE: "  " } };

function flowWith(history: SuggestionHistoryEntry[], runs: ReviewRun[] = [run("RUNNING"), run("SUCCEEDED")]) {
  const getRun = vi.fn<(runId: string) => Promise<ReviewRun>>();
  runs.forEach((item) => getRun.mockResolvedValueOnce(item));
  return {
    requestSuggestion: vi.fn().mockResolvedValue({ reviewId: "revw_001", runId: "run_004", stage: "RA_SUGGEST", runStatus: "QUEUED", location: null }),
    getRun,
    getReview: vi.fn().mockResolvedValue(detail(history)),
  };
}

describe("AI 추천 문구 창 서버 연결", () => {
  it("강조할 내용은 한글 이름으로, 빈 제품 정보는 빼고 보낸다", () => {
    expect(toSuggestionRequestInput(request)).toEqual({ emphasisPoints: ["원재료", "맛"], baseCopy: "바탕 문구", additionalProductInfo: { MAIN_INGREDIENT: "여주" }, skippedInfo: [] });
    expect(toSuggestionRequestInput({ emphasis: [], baseCopy: "   ", productInfo: {} }).baseCopy).toBeNull();
  });

  it("뺀 정보는 skippedInfo로 보내고, 값을 입력한 정보는 빼지 않는다", () => {
    const input = toSuggestionRequestInput({ ...request, skipped: ["ORIGIN_MANUFACTURING", "MAIN_INGREDIENT", "ORIGIN_MANUFACTURING"] });
    expect(input.skippedInfo).toEqual(["ORIGIN_MANUFACTURING"]);
  });

  it("요청 → 끝날 때까지 상태 확인 → 추천 기록에서 같은 runId 결과를 읽는다", async () => {
    const flow = flowWith([entry({ runId: "run_001", suggestion: { ...suggested, items: [{ text: "예전 문구", reason: "" }] } }), entry({ suggestion: suggested, canRecheck: true })]);
    const result = await createRestSuggestionChat(flow, "revw_001", noWait).send(request, { signal: new AbortController().signal });
    expect(flow.requestSuggestion).toHaveBeenCalledWith("revw_001", { emphasisPoints: ["원재료", "맛"], baseCopy: "바탕 문구", additionalProductInfo: { MAIN_INGREDIENT: "여주" }, skippedInfo: [] });
    expect(flow.getRun).toHaveBeenCalledTimes(2);
    expect(result).toEqual({ runStatus: "SUCCEEDED", suggestion: suggested, runId: "run_004" });
  });

  it("가드레일 거절은 reply로, 실패는 FAILED와 오류 문구로 돌려준다", () => {
    const reply = { type: "REJECTED" as const, reason: "PRIVACY" as const, message: "개인정보가 포함된 입력은 처리할 수 없습니다." };
    expect(historyEntryToResult(entry({ reply }))).toEqual({ runStatus: "SUCCEEDED", reply, runId: "run_004" });
    expect(historyEntryToResult(entry({ runStatus: "FAILED", error: { code: "RUN_TIMEOUT", message: "시간이 초과되었습니다.", retryable: false } })))
      .toEqual({ runStatus: "FAILED", error: { code: "RUN_TIMEOUT", message: "시간이 초과되었습니다.", retryable: true }, runId: "run_004" });
    expect(historyEntryToResult(entry({ runStatus: "RUNNING" }))).toBeNull();
  });

  it("기다리는 동안 진행 기록(SUGGEST_*)을 읽어 단계를 알리고, 끝나면 그만 읽는다", async () => {
    const flow = flowWith([entry({ suggestion: suggested })]);
    const slow = (value: ReviewRun) => new Promise<ReviewRun>((resolve) => setTimeout(() => resolve(value), 20));
    flow.getRun.mockReset();
    flow.getRun.mockImplementationOnce(() => slow(run("RUNNING"))).mockResolvedValueOnce(run("SUCCEEDED"));
    const getRunEvents = vi.fn().mockResolvedValue({ runId: "run_004", runStatus: "RUNNING", lastSeq: 2, items: [
      { seq: 1, step: "SUGGEST_ANALYZING", status: "STARTED", occurredAt: "" },
      { seq: 2, step: "SUGGEST_WRITING", status: "STARTED", occurredAt: "" },
    ] });
    const onStep = vi.fn();
    await createRestSuggestionChat({ ...flow, getRunEvents }, "revw_001", noWait).send(request, { signal: new AbortController().signal, onStep });
    expect(getRunEvents).toHaveBeenCalledWith("run_004", 0);
    expect(onStep).toHaveBeenCalledWith(2);
    const calls = getRunEvents.mock.calls.length;
    await new Promise((resolve) => setTimeout(resolve, 1100));
    expect(getRunEvents.mock.calls.length).toBe(calls);
  });

  it("SSE로 받은 만드는 중인 문구(SUGGEST_DRAFT)와 단계를 알리고, 끝나면 연결을 닫는다", async () => {
    const flow = flowWith([entry({ suggestion: suggested })]);
    const close = vi.fn();
    const streamRunEvents = vi.fn((_runId: string, _after: number, handlers: { onEvent: (event: { seq: number; step: string; status: string; occurredAt: string; data?: Record<string, unknown> }) => void }) => {
      handlers.onEvent({ seq: 1, step: "SUGGEST_WRITING", status: "STARTED", occurredAt: "" });
      handlers.onEvent({ seq: 2, step: "SUGGEST_DRAFT", status: "STARTED", occurredAt: "", data: { count: 1 } });
      handlers.onEvent({ seq: 3, step: "SUGGEST_DRAFT", status: "STARTED", occurredAt: "", data: { count: 2 } });
      handlers.onEvent({ seq: 2, step: "SUGGEST_DRAFT", status: "STARTED", occurredAt: "", data: { count: 1 } });
      handlers.onEvent({ seq: 4, step: "SUGGEST_CHECKING", status: "STARTED", occurredAt: "", data: { current: 1, total: 3, text: "검증 전 문구", result: "CHECKING" } });
      handlers.onEvent({ seq: 5, step: "SUGGEST_CHECKING", status: "DONE", occurredAt: "", data: { current: 1, total: 3, text: "여주로 만든", result: "PASSED" } });
      return close;
    });
    const getRunEvents = vi.fn();
    const onStep = vi.fn(), onDraft = vi.fn(), onCheck = vi.fn();
    await createRestSuggestionChat({ ...flow, getRunEvents, streamRunEvents }, "revw_001", noWait).send(request, { signal: new AbortController().signal, onStep, onDraft, onCheck });
    expect(onCheck.mock.calls).toEqual([[{ current: 1, result: "CHECKING" }], [{ current: 1, result: "PASSED", text: "여주로 만든" }]]);  // 통과 전 문구는 넘기지 않는다
    expect(onStep).toHaveBeenLastCalledWith(3);
    expect(streamRunEvents).toHaveBeenCalledWith("run_004", 0, expect.anything());
    expect(onStep).toHaveBeenCalledWith(2);
    expect(onDraft.mock.calls).toEqual([[1], [2]]);  // 이미 받은 seq는 다시 쓰지 않는다
    expect(getRunEvents).not.toHaveBeenCalled();
    expect(close).toHaveBeenCalled();
  });
  it("SSE에 연결하지 못하면 1초 조회로 바꿔 계속 받는다", async () => {
    const flow = flowWith([entry({ suggestion: suggested })]);
    const streamRunEvents = vi.fn((_runId: string, _after: number, handlers: { onError: () => void }) => { handlers.onError(); return () => undefined; });
    const getRunEvents = vi.fn().mockResolvedValue({ runId: "run_004", runStatus: "RUNNING", lastSeq: 1, items: [
      { seq: 1, step: "SUGGEST_DRAFT", status: "STARTED", occurredAt: "", data: { count: 1 } },
    ] });
    const onDraft = vi.fn();
    await createRestSuggestionChat({ ...flow, getRunEvents, streamRunEvents }, "revw_001", noWait).send(request, { signal: new AbortController().signal, onDraft });
    expect(getRunEvents).toHaveBeenCalledWith("run_004", 0);
    expect(onDraft).toHaveBeenCalledWith(1);
  });
  it("추천 기록에 없으면 실행 상태의 오류를 보여준다", async () => {
    const flow = flowWith([], [run("FAILED", { code: "AGENT_UNAVAILABLE", message: "Agent에 연결하지 못했습니다.", retryable: true })]);
    const result = await createRestSuggestionChat(flow, "revw_001", noWait).send(request, { signal: new AbortController().signal });
    expect(result).toEqual({ runStatus: "FAILED", error: { code: "AGENT_UNAVAILABLE", message: "Agent에 연결하지 못했습니다.", retryable: true }, runId: "run_004" });
  });

  it("새로고침 전에 보낸 추천은 새로 요청하지 않고 결과만 기다린다", async () => {
    const flow = flowWith([entry({ suggestion: suggested, canRecheck: true })]);
    const result = await createRestSuggestionChat(flow, "revw_001", noWait).resume!("run_004", { signal: new AbortController().signal });
    expect(flow.requestSuggestion).not.toHaveBeenCalled();
    expect(result).toMatchObject({ runStatus: "SUCCEEDED", runId: "run_004" });
  });

  it("이미 실행 중(409)이면 잠시 후 다시 시도하라고 안내한다", async () => {
    const flow = flowWith([]);
    flow.requestSuggestion.mockRejectedValue(createApiError("http", "conflict", { code: "STATE_CONFLICT" }, 409));
    const result = await createRestSuggestionChat(flow, "revw_001", noWait).send(request, { signal: new AbortController().signal });
    expect(result.runStatus).toBe("FAILED");
    expect(result.runStatus === "FAILED" && result.error.message).toMatch(/잠시 후 다시 시도/);
    expect(flow.getRun).not.toHaveBeenCalled();
  });

  it("중지하면 결과를 읽지 않고 중지 오류를 그대로 던진다", async () => {
    const flow = flowWith([entry({ suggestion: suggested })], [run("RUNNING")]);
    const controller = new AbortController();
    const wait = () => { controller.abort(); return Promise.reject(Object.assign(new Error("중지"), { name: "AbortError" })); };
    await expect(createRestSuggestionChat(flow, "revw_001", { wait, delays: [0] }).send(request, { signal: controller.signal })).rejects.toMatchObject({ name: "AbortError" });
    expect(flow.getReview).not.toHaveBeenCalled();
  });
});
