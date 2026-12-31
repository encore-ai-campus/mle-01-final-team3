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
  it("draws a burst of graph steps right away while the run is live", async () => {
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
      expect(container.querySelector(".trace-flow-node--selected")).not.toBeNull();
    } finally { vi.useRealTimers(); }
  });
  it("calls onSettled once the run has ended", async () => {
    vi.useFakeTimers();
    const onSettled = vi.fn();
    const getRunEvents = vi.fn()
      .mockResolvedValueOnce({ runId: "run_1", runStatus: "RUNNING", items: [events[0]], lastSeq: 1 })
      .mockResolvedValueOnce({ runId: "run_1", runStatus: "SUCCEEDED", items: [events[1]], lastSeq: 2 });
    try {
      render(<InferenceTrace reviewFlow={{ getRunEvents } as unknown as ReviewFlowApi} runId="run_1" mode="marketing" onSettled={onSettled} />);
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      expect(onSettled).not.toHaveBeenCalled();
      await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      expect(onSettled).toHaveBeenCalledTimes(1);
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
  it("groups repeated trace lines and lists each item like the legal report", async () => {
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
    // 매 줄 나오는 법령 이름은 줄여 쓰고, 원래 이름은 목록 아래에 한 번 적는다
    // 문서 이름만 연하게 그려서 글자가 나뉜다 → 줄 전체 글자로 찾는다
    const line = (text: string, selector = ".trace-lines > li") => screen.getByText((_, element) => element?.matches(selector) === true && element.textContent === text);
    // 12/24: 마케팅도 법무와 같은 형식 (조문 단위 이름, 문서 이름은 펼친 목록에서)
    expect(line("별표 1 제5호 사목 ‘조제유류 모유 동등·우수 오인’을 근거로 선택")).toBeInTheDocument();
    expect(screen.queryByText(/원본 줄|84~85행/)).not.toBeInTheDocument();
    expect(screen.queryByText(/page 203/)).not.toBeInTheDocument();
    // 후보 목록에 없던 조항이 뽑히면 어디서 왔는지 먼저 알리고, 후보 목록에도 함께 보여 준다
    expect(screen.getByText("상위 3건 밖에서 꼭 확인할 법령 1건 추가")).toBeInTheDocument();
    expect(screen.getByText("점수만으로는 핵심 조항이 빠질 수 있어 규칙으로 넣음")).toHaveClass("trace-lines__why");
    // 검토한 3건이 모두 제외되면 '남음'은 붙이지 않는다
    expect(screen.queryByText(/건 남음/)).not.toBeInTheDocument();
    expect(screen.getByText("법령 3건 + 최종 근거 1건")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "자세히 보기" }));
    // 후보 패널: 문서 이름 태그 + 건수 (태그 건수를 더하면 제목 건수)
    const lawGroup = screen.getByText("법령 3건", { selector: ".trace-panel b" }).parentElement!;
    expect(within(lawGroup).getByRole("listitem")).toHaveTextContent(`${doc}3건`);
    // 12/29: 마케팅 점수 상위 요약도 쪽 번호 없이, 같은 문서는 한 번만
    expect(document.querySelector(".trace-panel__foot")).toHaveTextContent(`법령 점수 상위: 「${doc}」`);
    expect(document.querySelector(".trace-panel__foot")?.textContent).not.toMatch(/쪽/);
    expect(screen.getByText("상위 목록 밖 최종 근거 1건", { selector: ".trace-panel b" }).parentElement).toHaveTextContent("조제유류 모유 동등·우수 오인");
    // 묶음은 처음에 접혀 있다
    expect(screen.queryByRole("listitem", { name: /203쪽/ })).not.toBeInTheDocument();
    expect(document.querySelector(".trace-sublist")).toBeNull();
    await userEvent.click(screen.getAllByRole("button", { name: "펼치기" })[1]);
    // 12/29: 마케팅은 쪽 번호를 빼고 같은 문서를 한 줄로 묶는다 ("「문서」 3곳")
    const sub = document.querySelector(".trace-sublist")!;
    expect(sub).toHaveClass("trace-sublist--numbered");
    expect(sub.querySelectorAll("li")).toHaveLength(1);
    expect(sub).toHaveTextContent(`「${doc}」 3곳`);
    expect(sub).not.toHaveTextContent("203쪽");
  });
  it("shows up to 5 document tags, folds the rest, and drops the count for single items", async () => {
    const candidates = Array.from({ length: 8 }, (_, i) => ({ chunkId: `r${i}`, label: "page 1", title: `리포트 ${i + 1}` }))
      .concat([{ chunkId: "r0b", label: "page 2", title: "리포트 1" }]);
    const items: RunEvent[] = [{ seq: 1, step: "CANDIDATES_FOUND", status: "DONE", occurredAt: at, data: { target: "CASE", candidates } }];
    render(<InferenceTrace reviewFlow={api(items)} runId="run_1" mode="marketing" />);
    await userEvent.click(await screen.findByRole("button", { name: "자세히 보기" }));
    const group = screen.getByText("사례 9건", { selector: ".trace-panel b" }).parentElement!;
    const chips = () => within(group).getAllByRole("listitem").map((li) => li.textContent);
    expect(chips()).toEqual(["리포트 12건", "리포트 2", "리포트 3", "리포트 4", "리포트 5"]);
    await userEvent.click(within(group).getByRole("button", { name: "외 3개 문서" }));
    expect(chips()).toHaveLength(8);
    await userEvent.click(within(group).getByRole("button", { name: "접기" }));
    expect(chips()).toHaveLength(5);
  });
  it("merges the final evidence panel by document for marketing, but not for legal", async () => {
    const book = "식품관련법 위반사례_식품안전나라";
    const selected = [
      { chunkId: "law:1", label: "제8조 제1항 제7호", title: "식품 등의 표시ㆍ광고에 관한 법률", kind: "LAW" },
      { chunkId: "case:1", label: "page 50", title: "식품 등 온라인 부당광고 사례집", kind: "CASE" },
      { chunkId: "rec:3530", label: "record 3530", title: book, kind: "CASE" },
      { chunkId: "rec:4352", label: "record 4352", title: book, kind: "CASE" },
    ];
    const items: RunEvent[] = [{ seq: 1, step: "EVIDENCE_SELECTED", status: "DONE", occurredAt: at, data: { selected } }];
    const view = render(<InferenceTrace reviewFlow={api(items)} runId="run_1" mode="marketing" />);
    await userEvent.click(await screen.findByRole("button", { name: "자세히 보기" }));
    const rows = [...document.querySelectorAll(".trace-panel li")].map((li) => li.textContent ?? "");
    expect(rows).toEqual(["법령「식품 등의 표시ㆍ광고에 관한 법률」 제8조 제1항 제7호", "사례「식품 등 온라인 부당광고 사례집」", `사례「${book}」 2곳`]);
    expect(rows.join()).not.toMatch(/쪽|번 사례/);
    view.unmount();
    render(<InferenceTrace reviewFlow={api(items)} runId="run_1" mode="legal" />);
    await userEvent.click(await screen.findByRole("button", { name: "자세히 보기" }));
    expect(document.querySelectorAll(".trace-panel li")).toHaveLength(4);
    expect(document.querySelector(".trace-panel")?.textContent).toContain("3530번 사례");
  });
  it("merges pages of the same document into one line for marketing", async () => {
    const { mergePages } = await import("../../api/runEvents");
    expect(mergePages(["「규격」 130쪽", "「고시」 3쪽", "「규격」 22쪽", "식품표시광고법 시행령 별표 1 제4호 나목"]))
      .toEqual(["「규격」 2곳", "「고시」", "식품표시광고법 시행령 별표 1 제4호 나목"]);
    expect(mergePages(["「위반사례」 639번 사례", "「위반사례」 4318번 사례"])).toEqual(["「위반사례」 2곳"]);
  });
  it("keeps the numbers connected: examined → remaining → rule additions → selected breakdown", async () => {
    const law = (id: string, label: string) => ({ chunkId: id, label, title: "식품위생법" });
    const shown = ["a", "b", "c", "d", "e"].map((id, index) => law(id, `제${index + 1}조`));
    const extra = law("x", "제20조"), linked = law("y", "제21조");
    const ev = (seq: number, kind: string, data: Record<string, unknown>): RunEvent => ({ seq, step: "LEGAL_TRACE", kind, status: "DONE", occurredAt: at, data });
    const items: RunEvent[] = [
      { seq: 1, step: "CANDIDATES_FOUND", status: "DONE", occurredAt: at, data: { target: "LAW", candidates: shown } },
      ...shown.map((node, index) => ev(2 + index, "EXAMINING", { node })),
      ...shown.slice(0, 3).map((node, index) => ev(7 + index, "DROPPED", { node, reason: "NOT_RETAINED" })),
      ev(10, "LOOKING", { node: extra }),
      ev(11, "HOP", { from: extra, to: linked, relation: "REFERENCES" }),
      ...[shown[3], shown[4], extra].map((node, index) => ev(12 + index, "SELECTED", { node, reason: "BEST_MATCH" })),
      ev(15, "SELECTED", { node: linked, reason: "GRAPH_LINKED" }),
    ];
    render(<InferenceTrace reviewFlow={api(items)} runId="run_1" mode="marketing" />);
    const dropped = await screen.findByText("법령 3건 제외 (최종 근거 목록에 남지 않음)");
    // 12/29: 남은 건수는 가운뎃점으로 잇지 않고 작은 태그로
    expect(within(dropped).getByText("2건 남음")).toHaveClass("trace-lines__badge");
    expect(dropped.textContent).not.toContain("·");
    // 필수 추가 줄은 그래프 탐색(찾는 중) 앞에 온다
    const texts = [...document.querySelectorAll(".trace-lines > li")].map((li) => li.textContent ?? "");
    const addAt = texts.findIndex((text) => text.startsWith("상위 5건 밖에서 꼭 확인할 법령 1건 추가"));
    expect(addAt).toBeGreaterThan(texts.findIndex((text) => text.includes("2건 남음")));
    expect(addAt).toBeLessThan(texts.findIndex((text) => text.includes("에서 찾는 중")));
    // 선택 줄: 어디서 온 근거인지 건수로
    // 선택 묶음을 펼치면 어디서 온 근거인지 소제목으로 나눠 보여 준다
    const chosen = screen.getByText(/4건 근거로 선택$/).closest("li")!;
    await userEvent.click(within(chosen).getByRole("button", { name: "펼치기" }));
    expect([...chosen.querySelectorAll(".trace-sublist li")].map((li) => li.textContent)).toEqual([
      "상위 5건에서 남은 조항 2건", "「식품위생법」 제4조", "「식품위생법」 제5조",
      "규칙으로 꼭 확인한 조항 1건", "「식품위생법」 제20조",
      "그래프로 연결된 조항 1건", "「식품위생법」 제21조",
    ]);
    // '남음' 묶음을 펼치면 제외한 3건이 아니라 남은 2건만
    await userEvent.click(within(dropped.closest("li")!).getByRole("button", { name: "펼치기" }));
    const sub = dropped.closest("li")!.querySelector(".trace-sublist")! as HTMLElement;
    expect([...sub.querySelectorAll("li")].map((li) => li.textContent)).toEqual(["「식품위생법」 제4조", "「식품위생법」 제5조"]);
  });
});
