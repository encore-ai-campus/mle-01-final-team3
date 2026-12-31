import { Position, type Edge, type Node } from "@xyflow/react";
import { asObject, prettyLabel, rows, type RunEvent } from "../../api/runEvents";
import { annexClause, HO_NAMES, violationNames, type AnnexClause } from "../../api/annex1Rows";

/**
 * 진행 기록 → 조문 탐색 경로 그래프 (시안 Main: 법령 → 조·별표 → 호 → 목 → 위반 유형).
 * 조문 위치를 알 수 있는 것만 그린다: 법 조문(제N조…)과 시행령 별표 1의 호·목.
 * 쪽 단위 자료와 사례는 그래프에 넣지 않고 개수만 알려 준다 (추론 과정 목록에서 확인).
 * 기록에 없는 연결은 만들지 않는다.
 */
const relationNames: Record<string, string> = { DEFINED_BY: "연결 조항", REFERENCES: "인용 조항", PART_OF: "상위 조항" };

export const COLUMN_GAP = 240;
export const ROW_GAP = 72;
export type TraceNodeState = "candidate" | "active" | "visited" | "selected" | "dropped" | "ancestor" | "violation" | "suitable";
export type TraceNodeData = { label: string; sub?: string; state: TraceNodeState; /** 이번에 처음 나타난 칸(등장 효과) */ fresh?: boolean };
type TraceNode = Node<TraceNodeData>;
type ChunkState = "candidate" | "visited" | "selected" | "dropped";
type Chunk = { id: string; label: string; title: string; kind: string; state: ChunkState };

export function violationName(code: string): string {
  return violationNames[code] ?? "";
}
/** 법 조문 번호만으로 된 chunkId (…:A008:P001:I005) */
const isArticle = (chunkId: string) => /^[^:]+(:[API]\d+)+$/.test(chunkId);
const articleLabel = (chunk: Chunk) => prettyLabel(chunk.label || chunk.id);
const shortLaw = (title: string) => title.replace(/^식품 등의 표시ㆍ광고에 관한 법률$/, "식품표시광고법").replace(/^식품 등의 표시ㆍ광고에 관한 법률 시행령$/, "식품표시광고법 시행령");

export interface TraceGraph { nodes: TraceNode[]; edges: Edge[]; rows: number; /** 그래프에 그리지 않은 법령 자료·사례 수 */ hidden: { law: number; cases: number } }

/** 기록이 한꺼번에 도착해도 차례로 보여 줄 때 한 칸을 띄우는 간격(ms) */
export const REPLAY_STEP_MS = 450;

/** 그래프 칸을 바꾸는 기록인지: 별표 1 행·법 조문을 보거나 고르거나 빼는 기록, 연결(HOP), 판정 */
export function isGraphStep(event: RunEvent): boolean {
  if (event.step === "JUDGED") return true;
  if (event.step !== "LEGAL_TRACE") return false;
  if (event.kind === "HOP") return true;
  const id = asObject(asObject(event.data).node).chunkId;
  if (typeof id !== "string") return false;
  const clause = annexClause(id);
  return Boolean(clause && !clause.note) || isArticle(id);
}

export function buildTraceGraph(events: RunEvent[], running = false, relationLabels: Record<string, string> = relationNames): TraceGraph {
  const sorted = [...events].sort((a, b) => a.seq - b.seq);
  const chunks = new Map<string, Chunk>();
  const hops: { from: string; to: string; relation: string }[] = [];
  const cited = new Set<string>();
  let current = "";
  let verdict: { decision: string; code: string } | null = null;
  const remember = (value: unknown, kind = "") => {
    const node = asObject(value);
    const id = typeof node.chunkId === "string" ? node.chunkId : "";
    if (!id) return "";
    const old = chunks.get(id);
    chunks.set(id, {
      id,
      label: typeof node.label === "string" && node.label ? node.label : old?.label ?? "",
      title: typeof node.title === "string" && node.title ? node.title : old?.title ?? "",
      kind: kind || (typeof node.kind === "string" ? node.kind : "") || old?.kind || "",
      state: old?.state ?? "candidate",
    });
    return id;
  };
  const mark = (id: string, state: ChunkState) => { const chunk = chunks.get(id); if (chunk) chunk.state = state; };
  for (const event of sorted) {
    const data = asObject(event.data);
    if (event.step === "CANDIDATES_FOUND") rows(data.candidates).forEach((candidate) => remember(candidate, data.target === "CASE" ? "CASE" : String(candidate.kind ?? "LAW")));
    if (event.kind === "FOUND") rows(data.nodes).forEach((node) => remember(node));
    if (event.kind === "HOP") {
      const from = remember(data.from), to = remember(data.to);
      if (from && to) hops.push({ from, to, relation: String(data.relation || "") });
    }
    if (event.kind === "LOOKING" || event.kind === "EXAMINING") {
      const id = remember(data.node);
      if (id) { const chunk = chunks.get(id)!; if (chunk.state === "candidate") chunk.state = "visited"; current = id; }
    }
    if (event.kind === "SELECTED" || event.kind === "DROPPED") {
      const id = remember(data.node);
      if (id) { mark(id, event.kind === "SELECTED" ? "selected" : "dropped"); if (current === id) current = ""; }
    }
    if (event.step === "EVIDENCE_SELECTED") rows(data.selected).forEach((item) => { const id = remember(item); if (id) mark(id, "selected"); });
    if (event.step === "JUDGED" && typeof data.decision === "string") {
      verdict = { decision: data.decision, code: typeof data.violationCode === "string" ? data.violationCode : "" };
      if (Array.isArray(data.citedIds)) data.citedIds.forEach((id) => { if (typeof id === "string") cited.add(id); });
    }
  }
  const active = running ? current : "";

  // 1) 분류: 별표 1의 행 / 법 조문 / 그 밖의 자료
  const annexRows: { chunk: Chunk; clause: AnnexClause }[] = [];
  const articles: Chunk[] = [];
  const hidden = { law: 0, cases: 0 };
  const hopEnds = new Set(hops.flatMap((hop) => [hop.from, hop.to]));
  for (const chunk of chunks.values()) {
    const clause = annexClause(chunk.id);
    if (clause && !clause.note) { annexRows.push({ chunk, clause }); continue; }
    if (chunk.kind !== "CASE" && isArticle(chunk.id) && (chunk.state === "selected" || hopEnds.has(chunk.id) || chunk.id === active)) { articles.push(chunk); continue; }
    if (chunk.state === "candidate") continue;
    if (chunk.kind === "CASE") hidden.cases += 1; else hidden.law += 1;
  }

  const nodes: TraceNode[] = [];
  const edges: Edge[] = [];
  const at = (id: string, data: TraceNodeData, column: number, row: number) => {
    nodes.push({ id, position: { x: column * COLUMN_GAP, y: row * ROW_GAP }, data, type: "trace", draggable: false, sourcePosition: Position.Right, targetPosition: Position.Left });
  };
  const edge = (source: string, target: string, kind: "hop" | "hierarchy" | "violation" | "suitable", label?: string) => {
    const id = `${kind}:${source}:${target}`;
    if (!edges.some((item) => item.id === id)) edges.push({ id, source, target, type: "smoothstep", label, className: `trace-flow-edge--${kind}`, animated: false });
  };
  const chosen = (chunk: Chunk) => chunk.state === "selected" || cited.has(chunk.id);
  const stateOf = (chunk: Chunk): TraceNodeState => chunk.id === active ? "active" : chosen(chunk) ? "selected" : chunk.state === "dropped" ? "dropped" : "visited";
  const decided = verdict as { decision: string; code: string } | null;
  const violationCode = decided?.decision === "UNSUITABLE" ? decided.code : "";
  const verdictSources: string[] = []; // 판정에 인용한 칸
  const codeSources: string[] = []; // 위반 유형과 같은 목·호 칸

  // 2) 별표 1: 호마다 한 칸, 근거로 고른 목만 호 오른쪽에
  let row = 0;
  const hoRows: number[] = [];
  const byHo = new Map<string, { chunk: Chunk; clause: AnnexClause }[]>();
  for (const item of annexRows) byHo.set(item.clause.ho, [...(byHo.get(item.clause.ho) ?? []), item]);
  const hoList = [...byHo.keys()].sort((a, b) => Number(a) - Number(b));
  for (const ho of hoList) {
    const items = byHo.get(ho)!;
    const anyChosen = items.some(({ chunk }) => chosen(chunk));
    const anyActive = items.some(({ chunk }) => chunk.id === active);
    const allDropped = items.every(({ chunk }) => chunk.state === "dropped");
    const hoId = `annex1:ho:${ho}`;
    at(hoId, { label: `제${ho}호`, sub: HO_NAMES[ho], state: anyActive ? "active" : anyChosen ? "selected" : allDropped ? "dropped" : "visited" }, 2, row);
    edge("annex1", hoId, "hierarchy");
    hoRows.push(row);
    const moks = items.filter(({ chunk, clause }) => clause.mok && (chosen(chunk) || chunk.id === active || clause.code === violationCode));
    moks.forEach(({ chunk, clause }, index) => {
      at(chunk.id, { label: `제${ho}호 ${clause.mok}목`, sub: violationName(clause.code), state: stateOf(chunk) }, 3, row + index);
      edge(hoId, chunk.id, "hierarchy");
      if (cited.has(chunk.id)) verdictSources.push(chunk.id);
      if (clause.code === violationCode) codeSources.push(chunk.id);
    });
    // 그 목의 행이 기록에 없거나 목이 없는 호면 호 칸에서 판정으로
    if (violationCode.split("-")[0] === ho && !moks.some(({ clause }) => clause.code === violationCode)) codeSources.push(hoId);
    // 목이 없는 호(제3호·제6호 등)가 인용되면 호에서 판정으로
    if (items.some(({ chunk, clause }) => !clause.mok && cited.has(chunk.id))) verdictSources.push(hoId);
    row += Math.max(1, moks.length);
  }
  const annexRow = hoRows.length ? (hoRows[0] + hoRows[hoRows.length - 1]) / 2 : 0;
  if (hoList.length) at("annex1", { label: "시행령 별표 1", sub: "부당한 표시 및 광고 내용", state: hoList.some((ho) => byHo.get(ho)!.some(({ chunk }) => chosen(chunk))) ? "selected" : "ancestor" }, 1, annexRow);

  // 3) 법 조문: 별표와 연결(HOP)된 조문은 별표 왼쪽, 나머지는 아래 줄
  const annexIds = new Set(annexRows.map(({ chunk }) => chunk.id));
  let articleRow = hoList.length ? annexRow : 0;
  let lowRow = hoList.length ? row : 0;
  for (const chunk of articles) {
    const link = hops.find((hop) => (hop.from === chunk.id && annexIds.has(hop.to)) || (hop.to === chunk.id && annexIds.has(hop.from)));
    const r = link && hoList.length ? articleRow : lowRow;
    at(chunk.id, { label: articleLabel(chunk), sub: shortLaw(chunk.title), state: stateOf(chunk) }, 0, r);
    if (link && hoList.length) { edge(chunk.id, "annex1", "hop", relationLabels[link.relation] ?? "연결"); articleRow += 1; } else lowRow += 1;
    if (cited.has(chunk.id)) verdictSources.push(chunk.id);
  }
  // 조문끼리의 연결
  for (const hop of hops) if (nodes.some((node) => node.id === hop.from) && nodes.some((node) => node.id === hop.to) && !annexIds.has(hop.from) && !annexIds.has(hop.to)) edge(hop.from, hop.to, "hop", relationLabels[hop.relation] ?? "연결");

  // 4) 판정 결과: 부적합이면 위반 유형, 적합이면 "위반 유형 없음"
  if (decided && nodes.length) {
    // 위반 유형과 같은 목·호에서 잇는다. 없으면 인용한 칸 → 고른 칸 → 마지막 칸 순으로 찾아 판정 칸이 홀로 남지 않게 한다
    const picked = nodes.filter((node) => node.data.state === "selected" && node.id !== "annex1").slice(-1).map((node) => node.id);
    // 별표 칸을 인용했으면 왼쪽 끝 조문에서는 잇지 않는다 (선이 다른 칸 뒤로 지나가 끊겨 보임)
    const annexSources = verdictSources.filter((id) => nodes.some((node) => node.id === id && node.position.x > 0));
    const sources = [codeSources, annexSources, verdictSources, picked, [nodes[nodes.length - 1].id]].find((ids) => ids.length) ?? [];
    const first = nodes.find((node) => node.id === sources[0]);
    const r = first ? first.position.y / ROW_GAP : 0;
    const column = Math.round(Math.max(...nodes.map((node) => node.position.x)) / COLUMN_GAP) + 1;
    if (decided.decision === "UNSUITABLE") at("violation", { label: decided.code ? `위반 유형 ${decided.code}` : "위반 의심", sub: violationName(decided.code), state: "violation" }, column, r);
    else at("violation", { label: "위반 유형 없음", sub: "판정: 적합", state: "suitable" }, column, r);
    // 적합이면 초록 선 (위반 선과 같은 빨간색이면 위반으로 오해할 수 있다)
    sources.forEach((id) => decided.decision === "UNSUITABLE" ? edge(id, "violation", "violation", "위반 유형") : edge(id, "violation", "suitable"));
  }
  const maxRow = nodes.reduce((max, node) => Math.max(max, node.position.y / ROW_GAP), 0);
  return { nodes, edges, rows: nodes.length ? Math.ceil(maxRow) + 1 : 0, hidden };
}
