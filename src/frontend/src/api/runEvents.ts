import type { RunStatus } from "./reviewFlowTypes";
export interface RunEvent { seq: number; step: string; kind?: string; status: string; occurredAt: string; data?: Record<string, unknown> }
export interface RunEventsResponse { runId: string; runStatus: RunStatus; items: RunEvent[]; lastSeq: number }
export const asObject = (value: unknown): Record<string, unknown> => value !== null && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
export const rows = (value: unknown): Record<string, unknown>[] => Array.isArray(value) ? value.map(asObject).filter((row) => Object.keys(row).length > 0) : [];
export const nodeLabel = (value: unknown): string => { const node = asObject(value); return String(node.label || node.chunkId || "이름 없는 근거"); };
export const reasonLabel: Record<string, string> = {
  LOW_RELEVANCE: "광고 문구와 관련이 적음", PRODUCT_CATEGORY_MISMATCH: "제품 분류와 맞지 않음", MISSING_PRODUCT_INFO: "판단에 필요한 제품 정보가 없음", CONDITION_NOT_MET: "조항의 적용 조건에 해당하지 않음", NOT_IN_FORCE: "기준일에 시행 중이 아님", DUPLICATE: "같은 내용의 근거가 이미 있음", OUT_OF_SLOTS: "근거 개수 한도를 넘음", NOT_RETAINED: "최종 근거 목록에 남지 않음", ORIGIN_NOT_SELECTED: "연결된 출발 조항이 근거로 뽑히지 않음", OUT_OF_SCOPE: "검색 범위에 해당하지 않음", SOURCE_UNVERIFIABLE: "원문을 확인할 수 없음", GRAPH_ERROR: "그래프 후보를 처리하지 못함", BEST_MATCH: "광고 문구와 가장 잘 맞음", GRAPH_LINKED: "그래프로 연결된 조항",
};
export function finalCandidates(events: RunEvent[]) {
  const states = new Map<string, { kind: string; label: string; reason: string }>();
  for (const event of [...events].sort((a, b) => a.seq - b.seq)) {
    if (event.kind !== "SELECTED" && event.kind !== "DROPPED") continue;
    const data = asObject(event.data), node = asObject(data.node), id = String(node.chunkId || "");
    if (id) states.set(id, { kind: event.kind, label: nodeLabel(node), reason: reasonLabel[String(data.reason)] || "사유 기록 없음" });
  }
  return [...states.values()];
}
