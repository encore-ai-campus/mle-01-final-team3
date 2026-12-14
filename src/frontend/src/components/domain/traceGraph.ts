import { Position, type Edge, type Node } from "@xyflow/react";
import { asObject, nodeLabel, rows, type RunEvent } from "../../api/runEvents";
import type { EvidenceHierarchy } from "../../api/reviewFlowTypes";

/**
 * 진행 기록 → 지식 그래프(왼쪽 → 오른쪽).
 * 광고 문구 → 찾은 후보 → 그래프로 이어진 조항 → 위반 유형.
 * 최종 근거는 보고서의 hierarchy로 "법령 → 조 → 항 → 호" 사슬을 그린다(상위가 왼쪽).
 * 기록에 없는 연결은 만들지 않는다.
 */
const relationNames: Record<string, string> = { DEFINED_BY: "연결 조항", REFERENCES: "인용 조항", PART_OF: "상위 조항" };
// 위반 유형 이름 (data/ontology_validation/law_violation_mapping.json, 백엔드 codes.py와 같은 코드)
const violationNames: Record<string, string> = { "1-가": "질병·질병군 발생 예방 내용", "1-나": "질병·질병군 치료효과 내용", "1-다": "질병 징후·증상 예방·치료효과", "1-라": "질병정보 활용 질병 연관성 암시", "2-가": "의약품 전용 명칭(한약 처방명 포함) 사용", "2-나": "의약품에 포함된다는 내용", "2-다": "의약품 대체 가능 내용", "2-라": "의약품 효능·질병치료효과 증대 내용", "3": "건강기능식품 오인", "4-가": "허가·신고·보고 사항과 다른 표현", "4-나": "미인정 기능성 표현(건기식)", "4-다": "제2조 각 호 사항을 사실과 다르게 표현", "4-라": "신체 기능·작용·효과·효능 표현", "4-마": "수상·인증·보증·선정·특허 사실과 다른 표현", "5-가": "공인되지 않은 제조방법 연구·발견 인용", "5-나": "사료·원재료 효능을 식품 효능으로 오인", "5-다": "감사장·체험기·한방·특수제법 등 현혹", "5-라": "의사·약사·교수 등 보증·추천·사용 표현", "5-마": "외국어 남용 등 외국 제품·기술 제휴 혼동", "5-바": "조제유류 용기·포장 유아·여성 사진·그림", "5-사": "조제유류 모유 동등·우수 오인", "5-아": "인정사항 일부 삭제·변경으로 기능·효과 오인", "5-자": "미인정 기능성을 인정된 것처럼 표현", "5-차": "이온수·생명수·약수 등 추상적 용어", "5-카": "금지 식품첨가물 무첨가 강조로 오인", "6": "다른 업체·제품 비방", "7-가": "비교대상·기준·방법이 부적정한 비교", "7-나": "미사용 원재료·성분 강조로 간접 차별", "8": "사행심 조장·음란 표현", "법8-1-9": "타 물품 상호·상표·용기 오인·혼동", "법8-1-10": "심의 미이행 광고" };

export const COLUMN_GAP = 270;
export const ROW_GAP = 76;
export type TraceNodeState = "candidate" | "active" | "visited" | "selected" | "dropped" | "ancestor" | "violation" | "ad";
export type TraceNodeData = { label: string; sub?: string; state: TraceNodeState; /** 이번에 처음 나타난 칸(등장 효과) */ fresh?: boolean };
type TraceNode = Node<TraceNodeData>;

export function violationName(code: string): string {
  return violationNames[code] ?? "";
}

export function buildTraceGraph(events: RunEvent[], adCopy: string, hierarchies: EvidenceHierarchy[] = [], running = false, relationLabels: Record<string, string> = relationNames): { nodes: TraceNode[]; edges: Edge[]; rows: number } {
  const sorted = [...events].sort((a, b) => a.seq - b.seq);
  const info = new Map<string, { label: string; sub: string; searched: boolean; state: TraceNodeState; order: number }>();
  const hops: { from: string; to: string; relation: string; seq: number }[] = [];
  let current = "";
  const remember = (value: unknown, seq: number, searched = false) => {
    const node = asObject(value);
    const id = typeof node.chunkId === "string" ? node.chunkId : "";
    if (!id) return "";
    const old = info.get(id);
    const label = typeof node.label === "string" && node.label ? node.label : old?.label ?? nodeLabel(node);
    const sub = typeof node.title === "string" && node.title && node.title !== label ? node.title : old?.sub ?? "";
    info.set(id, { label, sub, searched: searched || Boolean(old?.searched), state: old?.state ?? "candidate", order: old?.order ?? seq });
    return id;
  };
  let violation: { code: string; cited: string[] } | null = null;
  for (const event of sorted) {
    const data = asObject(event.data);
    if (event.step === "CANDIDATES_FOUND") rows(data.candidates).forEach((candidate) => remember(candidate, event.seq, true));
    if (event.kind === "FOUND") rows(data.nodes).forEach((node) => remember(node, event.seq));
    if (event.kind === "HOP") {
      const from = remember(data.from, event.seq), to = remember(data.to, event.seq);
      if (from && to) hops.push({ from, to, relation: String(data.relation || ""), seq: event.seq });
    }
    if (event.kind === "LOOKING" || event.kind === "EXAMINING") {
      const id = remember(data.node, event.seq);
      if (id) { const item = info.get(id)!; if (item.state !== "selected" && item.state !== "dropped") item.state = "visited"; current = id; }
    }
    if (event.kind === "SELECTED" || event.kind === "DROPPED") {
      const id = remember(data.node, event.seq);
      if (id) { info.get(id)!.state = event.kind === "SELECTED" ? "selected" : "dropped"; if (current === id) current = ""; }
    }
    if (event.step === "EVIDENCE_SELECTED") rows(data.selected).forEach((candidate) => {
      const id = remember(candidate, event.seq);
      if (id) info.get(id)!.state = "selected";
    });
    if (event.step === "JUDGED" && data.decision === "UNSUITABLE" && typeof data.violationCode === "string" && data.violationCode) {
      violation = { code: data.violationCode, cited: Array.isArray(data.citedIds) ? data.citedIds.filter((id): id is string => typeof id === "string") : [] };
    }
  }
  if (running && current && info.has(current)) info.get(current)!.state = "active";

  const nodes: TraceNode[] = [];
  const edges: Edge[] = [];
  const placed = new Map<string, TraceNode>();
  const taken = new Set<string>();
  let nextRow = 0;
  const free = (column: number, row: number) => { let r = row; while (taken.has(`${column}:${r}`)) r += 1; return r; };
  const place = (id: string, data: TraceNodeData, column: number, row: number) => {
    const r = free(column, row);
    taken.add(`${column}:${r}`);
    nextRow = Math.max(nextRow, r + 1);
    const node: TraceNode = { id, position: { x: column * COLUMN_GAP, y: r * ROW_GAP }, data, type: "trace", draggable: false, sourcePosition: Position.Right, targetPosition: Position.Left };
    nodes.push(node); placed.set(id, node);
    return node;
  };
  const edge = (source: string, target: string, kind: "search" | "hop" | "hierarchy" | "violation", label?: string) => {
    const id = `${kind}:${source}:${target}`;
    if (edges.some((item) => item.id === id)) return;
    edges.push({ id, source, target, type: "smoothstep", label, className: `trace-flow-edge--${kind}`, animated: false });
  };

  // 광고 문구는 첫 줄, 맨 왼쪽
  place("ad-copy", { label: adCopy, state: "ad" }, 0, 0);
  nextRow = 0;

  // 최종 근거의 상위 사슬 (보고서 hierarchy)
  const chains = new Map<string, { id: string; label: string }[]>();
  for (const hierarchy of hierarchies) {
    if (chains.has(hierarchy.targetChunkId)) continue;
    const byId = new Map(hierarchy.nodes.map((node) => [node.id, node]));
    const target = byId.get(hierarchy.targetChunkId);
    if (!target) continue;
    const chain = [{ id: target.id, label: target.label }];
    const seen = new Set([target.id]);
    let child = target.id;
    for (;;) {
      const up = hierarchy.edges.find((item) => item.fromId === child && byId.has(item.toId));
      if (!up || seen.has(up.toId)) break;
      const parent = byId.get(up.toId)!;
      chain.unshift({ id: `hierarchy:${hierarchy.documentId}:${parent.id}`, label: parent.label });
      seen.add(parent.id); child = parent.id;
    }
    chains.set(hierarchy.targetChunkId, chain);
  }

  const ordered = [...info.entries()].sort((a, b) => a[1].order - b[1].order);
  const hopTargets = new Set(hops.map((hop) => hop.to));
  // 1) 검색으로 찾은 후보 (최종 근거면 상위 사슬과 함께 한 줄에)
  for (const [id, item] of ordered) {
    if (!item.searched && !(chains.has(id) && !hopTargets.has(id))) continue;
    const chain = chains.get(id);
    const row = nextRow;
    if (chain && chain.length > 1) {
      chain.slice(0, -1).forEach((ancestor, index) => {
        if (!placed.has(ancestor.id)) place(ancestor.id, { label: ancestor.label, state: "ancestor" }, index + 1, row);
        if (index > 0) edge(chain[index - 1].id, ancestor.id, "hierarchy");
      });
      edge("ad-copy", chain[0].id, "search");
      place(id, { label: chain[chain.length - 1].label, sub: item.sub, state: item.state }, chain.length, row);
      edge(chain[chain.length - 2].id, id, "hierarchy");
    } else {
      place(id, { label: item.label, sub: item.sub, state: item.state }, 1, row);
      edge("ad-copy", id, "search");
    }
  }
  // 2) 그래프로 이어진 조항: 출발 조항 오른쪽
  for (const hop of hops) {
    const from = placed.get(hop.from);
    if (!from) {
      const item = info.get(hop.from)!;
      place(hop.from, { label: item.label, sub: item.sub, state: item.state }, 1, nextRow);
    }
    if (!placed.has(hop.to)) {
      const item = info.get(hop.to)!;
      const source = placed.get(hop.from)!;
      place(hop.to, { label: item.label, sub: item.sub, state: item.state }, Math.round(source.position.x / COLUMN_GAP) + 1, Math.round(source.position.y / ROW_GAP));
    }
    edge(hop.from, hop.to, "hop", relationLabels[hop.relation] ?? "연결");
  }
  // 3) 나머지 (검토만 한 조항 등)
  for (const [id, item] of ordered) {
    if (!placed.has(id)) place(id, { label: item.label, sub: item.sub, state: item.state }, 1, nextRow);
  }
  // 4) 위반 유형 (부적합 판정일 때만)
  if (violation) {
    const maxColumn = Math.max(...nodes.map((node) => Math.round(node.position.x / COLUMN_GAP)));
    const sources = (violation.cited.length ? violation.cited : [...info.entries()].filter(([, item]) => item.state === "selected").map(([id]) => id)).filter((id) => placed.has(id));
    const firstRow = sources.length ? Math.round(placed.get(sources[0])!.position.y / ROW_GAP) : 0;
    const name = violationName(violation.code);
    place("violation", { label: `위반 유형 ${violation.code}`, sub: name, state: "violation" }, maxColumn + 1, firstRow);
    sources.forEach((id) => edge(id, "violation", "violation", "위반 유형"));
  }
  return { nodes, edges, rows: Math.max(1, ...nodes.map((node) => Math.round(node.position.y / ROW_GAP) + 1)) };
}
