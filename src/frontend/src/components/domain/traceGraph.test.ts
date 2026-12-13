import { describe, expect, it } from "vitest";
import { buildTraceGraph } from "./traceGraph";
import type { RunEvent } from "../../api/runEvents";
import type { EvidenceHierarchy } from "../../api/reviewFlowTypes";
const at = "2026-12-11T10:00:00+09:00";
const event = (seq: number, step: string, data: Record<string, unknown>, kind?: string): RunEvent => ({ seq, step, data, kind, status: "DONE", occurredAt: at });
const hierarchy: EvidenceHierarchy = {
  documentId: "food-law", targetChunkId: "law:8-1-2", complete: true, issues: [],
  nodes: [
    { id: "food-law", nodeType: "DOCUMENT", label: "식품표시광고법", documentId: "food-law", parentId: null, article: null, paragraph: null, item: null, subitem: null, sourcePage: null, sourceSpan: null, documentVersion: null },
    { id: "law:8", nodeType: "ARTICLE", label: "제8조", documentId: "food-law", parentId: "food-law", article: 8, paragraph: null, item: null, subitem: null, sourcePage: null, sourceSpan: null, documentVersion: null },
    { id: "law:8-1", nodeType: "PARAGRAPH", label: "제8조 제1항", documentId: "food-law", parentId: "law:8", article: 8, paragraph: 1, item: null, subitem: null, sourcePage: null, sourceSpan: null, documentVersion: null },
    { id: "law:8-1-2", nodeType: "ITEM", label: "제8조 제1항 제2호", documentId: "food-law", parentId: "law:8-1", article: 8, paragraph: 1, item: 2, subitem: null, sourcePage: null, sourceSpan: null, documentVersion: null },
    { id: "unrelated", nodeType: "ARTICLE", label: "다른 조항", documentId: "food-law", parentId: null, article: 9, paragraph: null, item: null, subitem: null, sourcePage: null, sourceSpan: null, documentVersion: null },
  ],
  edges: [
    { type: "PARENT", fromId: "law:8-1-2", toId: "law:8-1", direction: "OUTGOING", basis: "CHUNK_METADATA" },
    { type: "PARENT", fromId: "law:8-1", toId: "law:8", direction: "OUTGOING", basis: "CHUNK_METADATA" },
    { type: "BELONGS_TO_DOCUMENT", fromId: "law:8", toId: "food-law", direction: "OUTGOING", basis: "CHUNK_METADATA" },
  ],
};
describe("trace graph", () => {
  it("places ad copy, search candidates, graph links and selections left to right", () => {
    const graph = buildTraceGraph([
      event(1, "CANDIDATES_FOUND", { target: "LAW", candidates: [{ chunkId: "law:8", label: "제8조" }] }),
      event(2, "LEGAL_TRACE", { from: { chunkId: "law:8", label: "제8조" }, to: { chunkId: "decree:3", label: "시행령 제3조" }, relation: "DEFINED_BY" }, "HOP"),
      event(3, "LEGAL_TRACE", { node: { chunkId: "decree:3", label: "시행령 제3조" }, reason: "GRAPH_LINKED" }, "SELECTED"),
    ], "광고 문구");
    const x = (id: string) => graph.nodes.find((node) => node.id === id)!.position.x;
    expect(graph.nodes.map((node) => node.id).sort()).toEqual(["ad-copy", "decree:3", "law:8"]);
    expect(x("ad-copy")).toBeLessThan(x("law:8"));
    expect(x("law:8")).toBeLessThan(x("decree:3"));
    expect(graph.edges).toEqual(expect.arrayContaining([expect.objectContaining({ source: "law:8", target: "decree:3", label: "연결 조항" })]));
    expect(graph.nodes.find((node) => node.id === "decree:3")?.data.state).toBe("selected");
  });
  it("deduplicates chunkId and uses the last status", () => {
    const graph = buildTraceGraph([
      event(1, "CANDIDATES_FOUND", { candidates: [{ chunkId: "law:8", label: "제8조" }] }),
      event(2, "LEGAL_TRACE", { node: { chunkId: "law:8", label: "제8조" }, reason: "LOW_RELEVANCE" }, "DROPPED"),
      event(3, "LEGAL_TRACE", { node: { chunkId: "law:8", label: "제8조" }, reason: "BEST_MATCH" }, "SELECTED"),
    ], "문구");
    expect(graph.nodes.filter((node) => node.id === "law:8")).toHaveLength(1);
    expect(graph.nodes.find((node) => node.id === "law:8")?.data.state).toBe("selected");
  });
  it("does not invent HOP edges", () => {
    const graph = buildTraceGraph([event(1, "CANDIDATES_FOUND", { candidates: [{ chunkId: "case:1", label: "사례" }] })], "문구");
    expect(graph.edges.filter((edge) => edge.source !== "ad-copy")).toHaveLength(0);
  });
  it("adds each recorded relation as it arrives and preserves known labels", () => {
    const first = event(1, "CANDIDATES_FOUND", { candidates: [{ chunkId: "law:8", label: "식품표시광고법 제8조" }] });
    const second = event(2, "LEGAL_TRACE", { from: { chunkId: "law:8" }, to: { chunkId: "rule:1", label: "별표 1" }, relation: "REFERENCES" }, "HOP");
    const third = event(3, "LEGAL_TRACE", { from: { chunkId: "rule:1" }, to: { chunkId: "decree:3", label: "시행령 제3조" }, relation: "PART_OF" }, "HOP");
    const start = buildTraceGraph([first], "광고 문구");
    const middle = buildTraceGraph([first, second], "광고 문구");
    const end = buildTraceGraph([first, second, third], "광고 문구");
    expect([start.nodes.length, middle.nodes.length, end.nodes.length]).toEqual([2, 3, 4]);
    expect([start.edges.length, middle.edges.length, end.edges.length]).toEqual([1, 2, 3]);
    expect(end.edges.map((edge) => edge.label).filter(Boolean)).toEqual(["인용 조항", "상위 조항"]);
    expect(end.nodes.find((node) => node.id === "law:8")?.data.label).toBe("식품표시광고법 제8조");
  });
  it("uses the latest per-node state for looking and dropped candidates", () => {
    const graph = buildTraceGraph([
      event(1, "CANDIDATES_FOUND", { candidates: [{ chunkId: "law:8", label: "제8조" }] }),
      event(2, "LEGAL_TRACE", { node: { chunkId: "law:8" } }, "LOOKING"),
      event(3, "LEGAL_TRACE", { node: { chunkId: "case:1", label: "사례 1" } }, "EXAMINING"),
      event(4, "LEGAL_TRACE", { node: { chunkId: "law:8" }, reason: "LOW_RELEVANCE" }, "DROPPED"),
    ], "문구");
    expect(graph.nodes.find((node) => node.id === "law:8")?.data.state).toBe("dropped");
    expect(graph.nodes.find((node) => node.id === "case:1")?.data.state).toBe("visited");
  });
  it("extends only a final report evidence through its recorded hierarchy", () => {
    const graph = buildTraceGraph([
      event(1, "CANDIDATES_FOUND", { candidates: [{ chunkId: "law:8-1-2", label: "제2호" }, { chunkId: "other", label: "다른 후보" }] }),
      event(2, "LEGAL_TRACE", { node: { chunkId: "law:8-1-2", label: "제2호" }, reason: "BEST_MATCH" }, "SELECTED"),
    ], "광고 문구", [hierarchy]);
    expect(graph.nodes.map((node) => node.data.label)).toEqual(expect.arrayContaining(["제8조 제1항 제2호", "제8조 제1항", "제8조", "식품표시광고법"]));
    expect(graph.nodes.some((node) => node.data.label === "다른 조항")).toBe(false);
    const hierarchyEdges = graph.edges.filter((edge) => edge.className === "trace-flow-edge--hierarchy");
    expect(hierarchyEdges).toHaveLength(3);
    expect(graph.edges).toEqual(expect.arrayContaining([expect.objectContaining({ source: "hierarchy:food-law:law:8-1", target: "law:8-1-2" })]));
    expect(graph.nodes.find((node) => node.id === "hierarchy:food-law:food-law")?.position.x).toBeLessThan(graph.nodes.find((node) => node.id === "law:8-1-2")!.position.x);
  });
  it("adds a violation node linked from the selected evidence", () => {
    const graph = buildTraceGraph([
      event(1, "LEGAL_TRACE", { node: { chunkId: "law:8", label: "제8조" }, reason: "BEST_MATCH" }, "SELECTED"),
      event(2, "JUDGED", { decision: "UNSUITABLE", violationCode: "3" }),
    ], "문구");
    expect(graph.nodes.find((node) => node.id === "violation")?.data).toMatchObject({ state: "violation", sub: "건강기능식품 오인" });
    expect(graph.edges).toEqual(expect.arrayContaining([expect.objectContaining({ source: "law:8", target: "violation" })]));
  });
  it("marks the last looked-at node active only while running", () => {
    const events = [event(1, "LEGAL_TRACE", { node: { chunkId: "law:8", label: "제8조" } }, "LOOKING")];
    expect(buildTraceGraph(events, "문구", [], true).nodes.find((node) => node.id === "law:8")?.data.state).toBe("active");
    expect(buildTraceGraph(events, "문구", [], false).nodes.find((node) => node.id === "law:8")?.data.state).toBe("visited");
  });
  it("does not duplicate a hierarchy cited by more than one finding", () => {
    const graph = buildTraceGraph([event(1, "LEGAL_TRACE", { node: { chunkId: "law:8-1-2", label: "제2호" }, reason: "BEST_MATCH" }, "SELECTED")], "문구", [hierarchy, hierarchy]);
    expect(graph.nodes.filter((node) => node.id === "hierarchy:food-law:law:8")).toHaveLength(1);
    expect(graph.edges.filter((edge) => edge.className === "trace-flow-edge--hierarchy")).toHaveLength(3);
  });
});
