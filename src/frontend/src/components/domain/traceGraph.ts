import { Position, type Edge, type Node } from "@xyflow/react";
import { asObject, nodeLabel, rows, type RunEvent } from "../../api/runEvents";
import type { EvidenceHierarchy } from "../../api/reviewFlowTypes";

const relationNames: Record<string, string> = { DEFINED_BY: "연결 조항", REFERENCES: "인용 조항", PART_OF: "상위 조항" };
type TraceNode = Node<{ label: string }>;
type TraceEdge = Edge;

export function buildTraceGraph(events: RunEvent[], adCopy: string, hierarchies: EvidenceHierarchy[] = []): { nodes: TraceNode[]; edges: TraceEdge[] } {
  const entities = new Map<string, { label: string; order: number; searched: boolean; status: string }>();
  const hops: { from: string; to: string; relation: string; seq: number }[] = [];
  const remember = (value: unknown, seq: number, searched = false) => {
    const node = asObject(value);
    const id = typeof node.chunkId === "string" ? node.chunkId : "";
    if (!id) return "";
    const old = entities.get(id);
    entities.set(id, { label: typeof node.label === "string" && node.label ? node.label : old?.label ?? nodeLabel(node), order: old?.order ?? seq, searched: searched || Boolean(old?.searched), status: old?.status ?? "" });
    return id;
  };
  for (const event of [...events].sort((a, b) => a.seq - b.seq)) {
    const data = asObject(event.data);
    if (event.step === "CANDIDATES_FOUND") rows(data.candidates).forEach((candidate) => remember(candidate, event.seq, true));
    if (event.kind === "FOUND") rows(data.nodes).forEach((node) => remember(node, event.seq));
    if (event.step === "EVIDENCE_SELECTED") rows(data.selected).forEach((candidate) => {
      const id = remember(candidate, event.seq);
      if (id) entities.get(id)!.status = "selected";
    });
    if (event.kind === "HOP") {
      const from = remember(data.from, event.seq), to = remember(data.to, event.seq);
      if (from && to) hops.push({ from, to, relation: String(data.relation || ""), seq: event.seq });
    }
    if (["LOOKING", "EXAMINING", "DROPPED", "SELECTED"].includes(event.kind ?? "")) {
      const id = remember(data.node, event.seq);
      if (id) entities.get(id)!.status = event.kind === "SELECTED" ? "selected" : event.kind === "DROPPED" ? "dropped" : "looking";
    }
    if (event.kind === "VIOLATION_CANDIDATE") remember(data.node, event.seq);
  }
  const depth = new Map<string, number>();
  entities.forEach((value, id) => depth.set(id, value.searched ? 1 : 2));
  for (let i = 0; i < entities.size; i++) {
    let changed = false;
    for (const hop of hops) {
      const next = Math.min(3, (depth.get(hop.from) ?? 1) + 1);
      if (next > (depth.get(hop.to) ?? 1)) { depth.set(hop.to, next); changed = true; }
    }
    if (!changed) break;
  }
  const columns = new Map<number, number>();
  const nodes: TraceNode[] = [{ id: "ad-copy", position: { x: 0, y: 0 }, data: { label: adCopy }, className: "trace-flow-node trace-flow-node--ad", type: "default", draggable: false, sourcePosition: Position.Right, targetPosition: Position.Left }];
  for (const [id, value] of [...entities].sort((a, b) => a[1].order - b[1].order)) {
    const column = value.status === "selected" && !value.searched ? Math.max(3, depth.get(id) ?? 1) : depth.get(id) ?? 1;
    const row = columns.get(column) ?? 0;
    columns.set(column, row + 1);
    nodes.push({ id, position: { x: column * 260, y: row * 115 }, data: { label: value.label }, className: `trace-flow-node trace-flow-node--${value.status || "candidate"}`, draggable: false, sourcePosition: Position.Right, targetPosition: Position.Left });
  }
  const edges: TraceEdge[] = [];
  entities.forEach((value, id) => {
    if (value.searched) edges.push({ id: `search:${id}`, source: "ad-copy", target: id, type: "smoothstep", animated: false, className: "trace-flow-edge--search" });
  });
  hops.forEach((hop) => edges.push({ id: `hop:${hop.seq}`, source: hop.from, target: hop.to, type: "smoothstep", label: relationNames[hop.relation] ?? "연결", className: "trace-flow-edge--hop" }));
  const placed = new Map(nodes.map((node) => [node.id, node]));
  const seenHierarchies = new Set<string>();
  for (const hierarchy of hierarchies) {
    const hierarchyKey = `${hierarchy.documentId}:${hierarchy.targetChunkId}`;
    if (seenHierarchies.has(hierarchyKey)) continue;
    seenHierarchies.add(hierarchyKey);
    const byId = new Map(hierarchy.nodes.map((node) => [node.id, node]));
    const target = byId.get(hierarchy.targetChunkId);
    if (!target) continue;
    let selected = placed.get(target.id);
    if (!selected) {
      const row = nodes.filter((node) => node.position.x === 780).length;
      selected = { id: target.id, position: { x: 780, y: row * 115 }, data: { label: target.label }, className: "trace-flow-node trace-flow-node--selected", draggable: false, sourcePosition: Position.Right, targetPosition: Position.Left };
      nodes.push(selected);
      placed.set(selected.id, selected);
    } else {
      selected.data = { label: target.label };
      selected.className = "trace-flow-node trace-flow-node--selected";
    }
    const visited = new Set([target.id]);
    let childId = target.id;
    let childNodeId = target.id;
    while (true) {
      const ownership = hierarchy.edges.find((edge) => edge.fromId === childId && byId.has(edge.toId));
      if (!ownership || visited.has(ownership.toId)) break;
      const child = placed.get(childNodeId)!;
      const parent = byId.get(ownership.toId)!;
      const parentId = placed.has(parent.id) ? parent.id : `hierarchy:${hierarchy.documentId}:${parent.id}`;
      let parentNode = placed.get(parentId);
      if (!parentNode) {
        parentNode = { id: parentId, position: { x: child.position.x + 260, y: child.position.y }, data: { label: parent.label }, className: "trace-flow-node trace-flow-node--ancestor", draggable: false, sourcePosition: Position.Right, targetPosition: Position.Left };
        nodes.push(parentNode);
        placed.set(parentId, parentNode);
      } else {
        parentNode.position = { ...parentNode.position, x: Math.max(parentNode.position.x, child.position.x + 260) };
      }
      edges.push({ id: `hierarchy:${hierarchy.documentId}:${childId}:${parent.id}`, source: child.id, target: parentId, type: "smoothstep", label: ownership.type === "BELONGS_TO_DOCUMENT" ? "소속 법령" : "상위 조항", className: "trace-flow-edge--hierarchy" });
      visited.add(parent.id);
      childId = parent.id;
      childNodeId = parentId;
    }
  }
  return { nodes, edges };
}
