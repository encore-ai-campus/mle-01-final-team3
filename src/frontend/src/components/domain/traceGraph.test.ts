import { describe, expect, it } from "vitest";
import { buildTraceGraph } from "./traceGraph";
import type { RunEvent } from "../../api/runEvents";
const at = "2026-12-11T10:00:00+09:00";
const event = (seq: number, step: string, data: Record<string, unknown>, kind?: string): RunEvent => ({ seq, step, data, kind, status: "DONE", occurredAt: at });
const DECREE = "식품 등의 표시ㆍ광고에 관한 법률 시행령";
// 시행령 별표 1 행: R030 = 제5호 사목, R026 = 제5호 다목, R003 = 제1호 가목
const row = (r: string, label = "별표 1 / 원본 줄 1-2") => ({ chunkId: `426e03491e10c123:B001:${r}`, label, title: DECREE });
const article = { chunkId: "7d237411cc7cb62e:A008:P001:I005", label: "제8조 제1항 제5호", title: "식품 등의 표시ㆍ광고에 관한 법률" };
const page = (n: number) => ({ chunkId: `c6e1f86dbab0f4c7:PG${n}:S0001`, label: `page ${n}, lines 1-2`, title: "건강기능식품의 기준 및 규격" });

describe("trace graph (법령 → 별표 → 호 → 목 → 위반 유형)", () => {
  const run = [
    event(1, "CANDIDATES_FOUND", { target: "LAW", candidates: [{ ...page(111), kind: "LAW" }, { ...row("R030"), kind: "LAW" }, { ...row("R003"), kind: "LAW" }] }),
    event(2, "LEGAL_TRACE", { node: page(111) }, "EXAMINING"),
    event(3, "LEGAL_TRACE", { node: page(111), reason: "NOT_RETAINED" }, "DROPPED"),
    event(4, "LEGAL_TRACE", { node: row("R003"), reason: "NOT_RETAINED" }, "DROPPED"),
    event(5, "LEGAL_TRACE", { node: row("R030") }, "LOOKING"),
    event(6, "LEGAL_TRACE", { from: row("R030"), to: article, relation: "DEFINED_BY" }, "HOP"),
    event(7, "LEGAL_TRACE", { node: row("R030"), reason: "BEST_MATCH" }, "SELECTED"),
    event(8, "LEGAL_TRACE", { node: row("R026"), reason: "BEST_MATCH" }, "SELECTED"),
    event(9, "LEGAL_TRACE", { node: article, reason: "GRAPH_LINKED" }, "SELECTED"),
    event(10, "CANDIDATES_FOUND", { target: "CASE", candidates: [{ chunkId: "case:1", label: "page 45, lines 1-2", kind: "CASE" }] }),
    event(11, "LEGAL_TRACE", { node: { chunkId: "case:1", label: "page 45, lines 1-2" }, reason: "BEST_MATCH" }, "SELECTED"),
    event(12, "JUDGED", { decision: "UNSUITABLE", violationCode: "5-사", citedIds: [row("R030").chunkId, "case:1"] }),
  ];
  const graph = buildTraceGraph(run);
  const node = (id: string) => graph.nodes.find((item) => item.id === id);
  const x = (id: string) => node(id)!.position.x;

  it("draws only the clause path, not page chunks or cases", () => {
    expect(graph.nodes.map((item) => item.data.label)).toEqual(expect.arrayContaining(["제8조 제1항 제5호", "시행령 별표 1", "제1호", "제5호", "제5호 사목", "제5호 다목", "위반 유형 5-사"]));
    expect(graph.nodes.some((item) => item.data.label.includes("쪽"))).toBe(false);
    expect(node("case:1")).toBeUndefined();
    expect(graph.hidden).toEqual({ law: 1, cases: 1 });
  });
  it("orders columns left to right: law → annex → 호 → 목 → violation", () => {
    expect(x(article.chunkId)).toBeLessThan(x("annex1"));
    expect(x("annex1")).toBeLessThan(x("annex1:ho:5"));
    expect(x("annex1:ho:5")).toBeLessThan(x(row("R030").chunkId));
    expect(x(row("R030").chunkId)).toBeLessThan(x("violation"));
  });
  it("names 목 by meaning and colors the chosen path", () => {
    expect(node(row("R030").chunkId)?.data).toMatchObject({ sub: "조제유류 모유 동등·우수 오인", state: "selected" });
    expect(node("annex1:ho:5")?.data).toMatchObject({ sub: "소비자 기만", state: "selected" });
    expect(node("annex1:ho:1")?.data.state).toBe("dropped");
    expect(node("violation")?.data).toMatchObject({ state: "violation", sub: "조제유류 모유 동등·우수 오인" });
  });
  it("links the recorded hop and the cited 목 to the violation", () => {
    expect(graph.edges).toEqual(expect.arrayContaining([
      expect.objectContaining({ source: article.chunkId, target: "annex1", label: "연결 조항" }),
      expect.objectContaining({ source: row("R030").chunkId, target: "violation" }),
    ]));
    expect(graph.edges.some((edge) => edge.source === row("R026").chunkId && edge.target === "violation")).toBe(false);
  });
  it("connects the violation to its own 목 even when the judge cited only the law article", () => {
    const events = [...run.slice(0, -1), event(12, "JUDGED", { decision: "UNSUITABLE", violationCode: "5-사", citedIds: [article.chunkId] })];
    const sources = buildTraceGraph(events).edges.filter((edge) => edge.target === "violation").map((edge) => edge.source);
    expect(sources).toEqual([row("R030").chunkId]);
  });
  it("never leaves the verdict box unconnected", () => {
    const sourcesOf = (violationCode: string | null) => buildTraceGraph([
      event(1, "LEGAL_TRACE", { node: row("R030") }, "LOOKING"),
      event(2, "LEGAL_TRACE", { node: row("R030"), reason: "NOT_RETAINED" }, "DROPPED"),
      event(3, "JUDGED", { decision: "UNSUITABLE", violationCode, citedIds: ["case:1"] }),
    ]).edges.filter((edge) => edge.target === "violation").map((edge) => edge.source);
    expect(sourcesOf("5-다")).toEqual(["annex1:ho:5"]);
    expect(sourcesOf("1-가")).toHaveLength(1);
    expect(sourcesOf(null)).toHaveLength(1);
  });
  it("shows 위반 유형 없음 for a suitable verdict", () => {
    const ok = buildTraceGraph([event(1, "LEGAL_TRACE", { node: row("R030"), reason: "BEST_MATCH" }, "SELECTED"), event(2, "JUDGED", { decision: "SUITABLE" })]);
    expect(ok.nodes.find((item) => item.id === "violation")?.data).toMatchObject({ label: "위반 유형 없음", state: "suitable" });
    const verdictEdges = ok.edges.filter((edge) => edge.target === "violation");
    expect(verdictEdges).toHaveLength(1);
    expect(verdictEdges[0].className).toBe("trace-flow-edge--suitable");
    expect(graph.edges.find((edge) => edge.target === "violation")?.className).toBe("trace-flow-edge--violation");
  });
  it("marks the clause being looked at active only while running", () => {
    const events = [event(1, "LEGAL_TRACE", { node: row("R030") }, "LOOKING")];
    expect(buildTraceGraph(events, true).nodes.find((item) => item.id === "annex1:ho:5")?.data.state).toBe("active");
    expect(buildTraceGraph(events, false).nodes.find((item) => item.id === "annex1:ho:5")?.data.state).toBe("visited");
  });
  it("is empty when no clause was touched", () => {
    const only = buildTraceGraph([event(1, "LEGAL_TRACE", { node: page(9), reason: "BEST_MATCH" }, "SELECTED")]);
    expect(only.nodes).toHaveLength(0);
    expect(only.hidden.law).toBe(1);
  });
  it("does not invent links between articles", () => {
    const only = buildTraceGraph([event(1, "LEGAL_TRACE", { node: article, reason: "BEST_MATCH" }, "SELECTED")]);
    expect(only.edges).toHaveLength(0);
  });
});
