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
    expect(await screen.findByText("확장 없음, 광고 문구 그대로 검색")).toBeInTheDocument();
    expect(screen.getByText("법령 1건")).toBeInTheDocument();
    expect(screen.getByText("제8조에서 연결 조항 시행령 제3조로 이동")).toBeInTheDocument();
    expect(screen.getByText("제8조는 제외 (광고 문구와 관련이 적음)")).toBeInTheDocument();
    expect(screen.getByText("제8조를 근거로 선택")).toBeInTheDocument();
    expect(screen.getByText("완료", { selector: ".trace-state__done" })).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "자세히 보기" })[0]);
    expect(screen.getByText("법령 1건", { selector: ".trace-panel b" })).toBeInTheDocument();
  });
  it("marks the input check, not AI judgment, when the guardrail blocks the run", async () => {
    const getRunEvents = vi.fn().mockResolvedValue({ runId: "run_1", runStatus: "FAILED", items: [], lastSeq: 0 });
    const { container } = render(<InferenceTrace reviewFlow={{ getRunEvents } as unknown as ReviewFlowApi} runId="run_1" mode="marketing" finished errorCode="GUARDRAIL_PII_SOLICITATION" />);
    expect(await screen.findByText("민감한 정보를 요구하는 표현이 있어 심의를 시작하지 않았습니다")).toBeInTheDocument();
    expect(screen.getByText("입력 내용 확인")).toBeInTheDocument();
    expect(container.querySelector(".trace-mark__done")).toBeNull();
    expect(screen.getByText("입력 내용 확인에서 멈춰 조문을 찾지 않았습니다.")).toBeInTheDocument();
  });
  it("does not tick AI judgment when a run fails before judging", async () => {
    const getRunEvents = vi.fn().mockResolvedValue({ runId: "run_1", runStatus: "FAILED", items: events.slice(0, 2), lastSeq: 2 });
    const { container } = render(<InferenceTrace reviewFlow={{ getRunEvents } as unknown as ReviewFlowApi} runId="run_1" mode="marketing" finished errorCode="AGENT_TIMEOUT" />);
    expect(await screen.findByText("이 단계에서 멈췄습니다")).toBeInTheDocument();
    expect(container.querySelectorAll(".trace-mark__done")).toHaveLength(2);
    expect(screen.queryByText("입력 내용 확인")).not.toBeInTheDocument();
  });
  it("appends each new step on the next poll", async () => {
    vi.useFakeTimers();
    const getRunEvents = vi.fn()
      .mockResolvedValueOnce({ runId: "run_1", runStatus: "RUNNING", items: [events[0]], lastSeq: 1 })
      .mockResolvedValueOnce({ runId: "run_1", runStatus: "SUCCEEDED", items: [events[1]], lastSeq: 2 });
    try {
      render(<InferenceTrace reviewFlow={{ getRunEvents } as unknown as ReviewFlowApi} runId="run_1" mode="marketing" />);
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      expect(screen.getByText("접수 완료")).toBeInTheDocument();
      expect(screen.getAllByText("대기").length).toBeGreaterThan(0);
      await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      expect(screen.getByText("확장 없음, 광고 문구 그대로 검색")).toBeInTheDocument();
      expect(getRunEvents).toHaveBeenNthCalledWith(2, "run_1", 1);
    } finally { vi.useRealTimers(); }
  });
  it("replays a burst of graph steps one by one while the run is live", async () => {
    vi.useFakeTimers();
    const row = (code: string) => ({ chunkId: `426e03491e10c123:B001:${code}`, label: code });
    const burst: RunEvent[] = [
      events[0],
      { seq: 2, step: "LEGAL_TRACE", kind: "LOOKING", status: "DONE", occurredAt: at, data: { node: row("R030") } },
      { seq: 3, step: "LEGAL_TRACE", kind: "SELECTED", status: "DONE", occurredAt: at, data: { node: row("R030") } },
    ];
    const getRunEvents = vi.fn().mockResolvedValue({ runId: "run_1", runStatus: "RUNNING", items: burst, lastSeq: 3 });
    try {
      const { container } = render(<InferenceTrace reviewFlow={{ getRunEvents } as unknown as ReviewFlowApi} runId="run_1" mode="marketing" />);
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      expect(container.querySelector(".trace-flow-node--active")).toBeNull();
      await act(async () => { await vi.advanceTimersByTimeAsync(450); });
      expect(container.querySelector(".trace-flow-node--active")).not.toBeNull();
      expect(screen.getByText("지금 보는 곳")).toBeInTheDocument();
      await act(async () => { await vi.advanceTimersByTimeAsync(450); });
      expect(container.querySelector(".trace-flow-node--active")).toBeNull();
      expect(container.querySelector(".trace-flow-node--selected")).not.toBeNull();
    } finally { vi.useRealTimers(); }
  });
  it("shows only the legend entries that appear in a finished graph", async () => {
    const row = { chunkId: "426e03491e10c123:B001:R030", label: "R030" };
    render(<InferenceTrace reviewFlow={api([events[0], { seq: 2, step: "LEGAL_TRACE", kind: "SELECTED", status: "DONE", occurredAt: at, data: { node: row } }])} runId="run_1" mode="marketing" />);
    expect(await screen.findByText("선택한 근거 경로")).toBeInTheDocument();
    expect(screen.queryByText("지금 보는 곳")).not.toBeInTheDocument();
    expect(screen.queryByText("제외한 후보")).not.toBeInTheDocument();
    expect(screen.queryByText("위반 유형")).not.toBeInTheDocument();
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
    expect(await screen.findByText("제8조 배제 (관련도 순위가 낮아 검토 대상에서 제외)")).toBeInTheDocument();
    expect(screen.getByText("제8조의 대응 조문 시행령 제3조 확인")).toBeInTheDocument();
    expect(screen.queryByText(/마케팅팀이 심의 중에 본 화면과/)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "조문 탐색 경로" })).toBeInTheDocument();
    expect(screen.getByText("조문 검토")).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(within(table).getByText("채택한 근거")).toBeInTheDocument();
    expect(within(table).queryByText("배제")).not.toBeInTheDocument();
    expect(within(table).getByText("직접 검색")).toBeInTheDocument();
  });
  it("groups repeated trace lines and shows document names instead of page positions", async () => {
    const doc = "건강기능식품의 기준 및 규격";
    const pages = [203, 117, 130].map((page) => ({ chunkId: `kfs:${page}`, label: `page ${page}, lines 1-9`, title: doc }));
    const annex = { chunkId: "426e03491e10c123:B001:R030", label: "별표 1 / 원본 줄 84-85", title: "식품 등의 표시ㆍ광고에 관한 법률 시행령" };
    const items: RunEvent[] = [
      { seq: 1, step: "CANDIDATES_FOUND", status: "DONE", occurredAt: at, data: { target: "LAW", candidates: pages.map(({ chunkId, label }) => ({ chunkId, label })) } },
      ...pages.map((page, index) => ({ seq: 2 + index, step: "LEGAL_TRACE", kind: "EXAMINING", status: "DONE", occurredAt: at, data: { node: page } })),
      ...pages.map((page, index) => ({ seq: 5 + index, step: "LEGAL_TRACE", kind: "DROPPED", status: "DONE", occurredAt: at, data: { node: page, reason: "NOT_RETAINED" } })),
      { seq: 8, step: "LEGAL_TRACE", kind: "SELECTED", status: "DONE", occurredAt: at, data: { node: annex, reason: "BEST_MATCH" } },
    ];
    render(<InferenceTrace reviewFlow={api(items)} runId="run_1" mode="marketing" />);
    expect(await screen.findByText("법령 후보 3건 검토")).toBeInTheDocument();
    expect(screen.getByText("법령 3건 제외 (최종 근거 목록에 남지 않음)")).toBeInTheDocument();
    // 별표 1 행은 "원본 줄" 대신 호·목과 뜻으로
    expect(screen.getByText("「식품 등의 표시ㆍ광고에 관한 법률 시행령」 별표 1 제5호 사목 ‘조제유류 모유 동등·우수 오인’을 근거로 선택")).toBeInTheDocument();
    expect(screen.queryByText(/원본 줄|84~85행/)).not.toBeInTheDocument();
    expect(screen.queryByText(/page 203/)).not.toBeInTheDocument();
    // 후보 목록에 없던 조항이 뽑히면 어디서 왔는지 먼저 알리고, 후보 목록에도 함께 보여 준다
    expect(screen.getByText("상위 후보 목록(3건) 밖에서 조건을 통과한 법령 1건 찾음")).toBeInTheDocument();
    expect(screen.getByText("법령 3건 + 최종 근거 1건")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "자세히 보기" }));
    expect(screen.getByText("법령 3건", { selector: ".trace-panel b" }).parentElement).toHaveTextContent(`「${doc}」 3건`);
    expect(screen.getByText("상위 목록 밖 최종 근거 1건", { selector: ".trace-panel b" }).parentElement).toHaveTextContent("조제유류 모유 동등·우수 오인");
    // 묶음은 처음에 접혀 있다
    expect(screen.queryByText(`「${doc}」 203쪽`)).not.toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "펼치기" })[1]);
    // 마케팅: 쪽 번호 없이 문서별로 묶는다
    expect(screen.getByText(`「${doc}」 3건`, { selector: ".trace-sublist li" })).toBeInTheDocument();
    expect(screen.queryByText(/203쪽/)).not.toBeInTheDocument();
  });
});
