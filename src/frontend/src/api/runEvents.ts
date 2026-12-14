import type { RunStatus } from "./reviewFlowTypes";
export interface RunEvent { seq: number; step: string; kind?: string; status: string; occurredAt: string; data?: Record<string, unknown> }
export interface RunEventsResponse { runId: string; runStatus: RunStatus; items: RunEvent[]; lastSeq: number }
export const asObject = (value: unknown): Record<string, unknown> => value !== null && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
export const rows = (value: unknown): Record<string, unknown>[] => Array.isArray(value) ? value.map(asObject).filter((row) => Object.keys(row).length > 0) : [];
export const nodeLabel = (value: unknown): string => { const node = asObject(value); return String(node.label || node.chunkId || "이름 없는 근거"); };
export const reasonLabel: Record<string, string> = {
  LOW_RELEVANCE: "광고 문구와 관련이 적음", PRODUCT_CATEGORY_MISMATCH: "제품 분류와 맞지 않음", MISSING_PRODUCT_INFO: "판단에 필요한 제품 정보가 없음", CONDITION_NOT_MET: "조항의 적용 조건에 해당하지 않음", NOT_IN_FORCE: "기준일에 시행 중이 아님", DUPLICATE: "같은 내용의 근거가 이미 있음", OUT_OF_SLOTS: "근거 개수 한도를 넘음", NOT_RETAINED: "최종 근거 목록에 남지 않음", ORIGIN_NOT_SELECTED: "연결된 출발 조항이 근거로 뽑히지 않음", OUT_OF_SCOPE: "검색 범위에 해당하지 않음", SOURCE_UNVERIFIABLE: "원문을 확인할 수 없음", GRAPH_ERROR: "그래프 후보를 처리하지 못함", BEST_MATCH: "광고 문구와 가장 잘 맞음", GRAPH_LINKED: "그래프로 연결된 조항",
};
/** 법무 화면용 사유 문구 (코드 뜻: docs/실시간_경로추적_진행기록_계약.md 사유 코드 표) */
export const legalReasonLabel: Record<string, string> = {
  LOW_RELEVANCE: "관련도 순위가 낮아 검토 대상에서 제외", PRODUCT_CATEGORY_MISMATCH: "적용 대상 제품 유형이 다름", MISSING_PRODUCT_INFO: "요건 판단에 필요한 제품 정보 부족", CONDITION_NOT_MET: "조문의 적용 요건 불충족", NOT_IN_FORCE: "기준일 현재 시행 중인 조문이 아님", DUPLICATE: "같은 취지의 근거가 이미 채택됨", OUT_OF_SLOTS: "근거 수 한도로 보고서에 싣지 않음", NOT_RETAINED: "최종 근거로 채택되지 않음 (구체 사유 미기록)", ORIGIN_NOT_SELECTED: "출발 조문이 채택되지 않아 연결 조문도 함께 배제", OUT_OF_SCOPE: "검토 범위 밖의 자료", SOURCE_UNVERIFIABLE: "원문을 확인할 수 없어 채택 보류", GRAPH_ERROR: "시스템 오류로 확인하지 못함 (재확인 필요)", BEST_MATCH: "광고 표현과 관련도가 가장 높음", GRAPH_LINKED: "채택 조문과 연결된 조문",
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
