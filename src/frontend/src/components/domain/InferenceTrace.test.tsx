import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { InferenceTrace } from "./InferenceTrace";
import type { ReviewFlowApi } from "../../api/reviewFlowApi";
import type { RunEvent } from "../../api/runEvents";

const at = "2026-12-11T10:00:00+09:00";
const node = { chunkId: "law:8", label: "제8조" };
const events: RunEvent[] = [
  { seq: 1, step: "ACCEPTED", status: "DONE", occurredAt: at },
  { seq: 2, step: "QUERY_EXPANDED", status: "DONE", occurredAt: at, data: { queries: [{ rule: "original", text: "광고 문구" }] } },
  { seq: 3, step: "CANDIDATES_FOUND", status: "DONE", occurredAt: at, data: { target: "LAW", candidates: [{ chunkId: "law:8" }] } },
  { seq: 4, step: "LEGAL_TRACE", kind: "HOP", status: "DONE", occurredAt: at, data: { from: node, to: { chunkId: "decree:3", label: "시행령 제3조" }, relation: "DEFINED_BY" } },
  { seq: 5, step: "LEGAL_TRACE", kind: "DROPPED", status: "DONE", occurredAt: at, data: { node, reason: "LOW_RELEVANCE" } },
  { seq: 6, step: "LEGAL_TRACE", kind: "SELECTED", status: "DONE", occurredAt: at, data: { node, reason: "BEST_MATCH" } },
];
function api(items: RunEvent[]) {
  return { getRunEvents: vi.fn().mockResolvedValue({ runId: "run_1", runStatus: "SUCCEEDED", items, lastSeq: items.at(-1)?.seq ?? 0 }) } as unknown as ReviewFlowApi;
}
describe("InferenceTrace", () => {
  it("shows intermediate search and graph results from actual events", async () => {
    render(<InferenceTrace reviewFlow={api(events)} runId="run_1" mode="marketing" />);
    expect(await screen.findByText("확장 검색어 0개")).toBeInTheDocument();
    expect(screen.getByText("법령 1건")).toBeInTheDocument();
    expect(screen.getByText("제8조에서 연결 조항 시행령 제3조로 이동")).toBeInTheDocument();
    expect(screen.getByText("제8조는 제외 · 광고 문구와 관련이 적음")).toBeInTheDocument();
    expect(screen.getByText("제8조를 근거로 선택")).toBeInTheDocument();
    expect(screen.getByText("완료", { selector: ".trace-state__done" })).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "자세히 보기" })[0]);
    expect(screen.getByText("광고 문구", { selector: ".trace-panel b" })).toBeInTheDocument();
  });
  it("appends each new step on the next poll", async () => {
    vi.useFakeTimers();
    const getRunEvents = vi.fn()
      .mockResolvedValueOnce({ runId: "run_1", runStatus: "RUNNING", items: [events[0]], lastSeq: 1 })
      .mockResolvedValueOnce({ runId: "run_1", runStatus: "SUCCEEDED", items: [events[1]], lastSeq: 2 });
    try {
      render(<InferenceTrace reviewFlow={{ getRunEvents } as unknown as ReviewFlowApi} runId="run_1" mode="marketing" />);
      await act(async () => { await Promise.resolve(); });
      expect(screen.getByText("접수 완료")).toBeInTheDocument();
      expect(screen.getAllByText("대기").length).toBeGreaterThan(0);
      await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
      expect(screen.getByText("확장 검색어 0개")).toBeInTheDocument();
      expect(getRunEvents).toHaveBeenNthCalledWith(2, "run_1", 1);
    } finally { vi.useRealTimers(); }
  });
  it.each([401, 403, 404])("stops polling on HTTP %i", async (statusCode) => {
    vi.useFakeTimers();
    const getRunEvents = vi.fn().mockRejectedValue({ kind: "http", statusCode, message: "조회할 수 없습니다." });
    try {
      render(<InferenceTrace reviewFlow={{ getRunEvents } as unknown as ReviewFlowApi} runId="run_1" mode="marketing" />);
      await act(async () => { await Promise.resolve(); });
      await act(async () => { await vi.advanceTimersByTimeAsync(20000); });
      expect(getRunEvents).toHaveBeenCalledTimes(1);
    } finally { vi.useRealTimers(); }
  });
  it("hides internal search method names from marketing", async () => {
    const candidate = { ...events[2], data: { target: "LAW", method: "vector_cypher+bm25_rrf", candidates: [{ chunkId: "law:8", label: "제8조" }] } };
    render(<InferenceTrace reviewFlow={api([candidate])} runId="run_1" mode="marketing" />);
    await screen.findByText("법령 1건");
    expect(screen.queryByText(/vector_cypher/)).not.toBeInTheDocument();
  });
  it("shows legal the same trace marketing saw", async () => {
    render(<InferenceTrace reviewFlow={api(events)} runId="run_1" mode="legal" adCopy="광고 문구" finished />);
    expect(await screen.findByText("제8조 배제 · 관련도 순위가 낮아 검토 대상에서 제외")).toBeInTheDocument();
    expect(screen.getByText("제8조의 대응 조문 시행령 제3조 확인")).toBeInTheDocument();
    expect(screen.queryByText(/마케팅팀이 심의 중에 본 화면과/)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "조문 탐색 경로" })).toBeInTheDocument();
    expect(screen.getByText("조문 검토")).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(within(table).getByText("채택")).toBeInTheDocument();
    expect(within(table).getByText("광고 표현과 관련도가 가장 높음")).toBeInTheDocument();
  });
});
