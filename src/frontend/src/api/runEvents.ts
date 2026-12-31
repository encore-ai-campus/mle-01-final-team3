import type { RunStatus } from "./reviewFlowTypes";
import { annexClause, annexName, annexTopic } from "./annex1Rows";
export interface RunEvent { seq: number; step: string; kind?: string; status: string; occurredAt: string; data?: Record<string, unknown> }
export interface RunEventsResponse { runId: string; runStatus: RunStatus; items: RunEvent[]; lastSeq: number }
export const asObject = (value: unknown): Record<string, unknown> => value !== null && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
export const rows = (value: unknown): Record<string, unknown>[] => Array.isArray(value) ? value.map(asObject).filter((row) => Object.keys(row).length > 0) : [];
export const nodeLabel = (value: unknown): string => { const node = asObject(value); return String(node.label || node.chunkId || "이름 없는 근거"); };
const PAGE_LABEL = /^page (\d+)(?:,\s*lines? [\d-]+)?$/i;
const ROW_LABEL = /^(.*?)\s*\/\s*원본 줄 (\d+)-(\d+)$/;
/** 사례 모음 파일(JSONL)의 한 줄 = 사례 하나. 청킹이 붙인 위치 표시 "record 4769" */
const RECORD_LABEL = /^record (\d+)$/i;
/** 검색 색인의 위치 표시를 읽기 쉽게: "page 203, lines 19-21" → "203쪽", "별표 1 / 원본 줄 7-16" → "별표 1", "record 4769" → "4769번 사례" */
export const prettyLabel = (label: string): string => {
  const text = label.trim();
  const page = PAGE_LABEL.exec(text);
  if (page) return `${page[1]}쪽`;
  const record = RECORD_LABEL.exec(text);
  if (record) return `${record[1]}번 사례`;
  const row = ROW_LABEL.exec(text);
  // 12/29: 원본 파일의 줄 번호는 사람이 봐도 뜻이 없어 뺀다 ("별표 25 / 원본 줄 16-23" → "별표 25"). 별표 1은 nodeName이 호·목 이름으로 바꾼다
  if (row) return row[1] || text;
  return text;
};
/** 문장 안에 섞인 위치 표시도 같은 방식으로 바꾼다 (사유 설명 등) */
export const prettyText = (text: string): string => text
  .replace(/page (\d+), lines? [\d-]+/gi, "$1쪽")
  .replace(/\brecord (\d+)/gi, "$1번 사례")
  .replace(/\s*\/\s*원본 줄 \d+-\d+/g, "");
/** 기록 전체에서 chunkId → 문서 이름. 후보 목록 기록에는 문서 이름이 없어서 뒤 기록에서 찾아 쓴다 */
export function titleIndex(events: RunEvent[]): Map<string, string> {
  const titles = new Map<string, string>();
  const add = (value: unknown) => { const node = asObject(value); if (typeof node.chunkId === "string" && typeof node.title === "string" && node.title) titles.set(node.chunkId, node.title); };
  for (const event of events) {
    const data = asObject(event.data);
    [data.node, data.from, data.to].forEach(add);
    [data.candidates, data.selected, data.nodes].forEach((list) => rows(list).forEach(add));
  }
  return titles;
}
/** 화면에 쓸 이름. 쪽 번호만 있는 이름표는 문서 이름을 꼭 붙이고, withDoc이면 조문에도 붙인다 */
export const nodeName = (value: unknown, titles?: Map<string, string>, withDoc = false): string => {
  const node = asObject(value);
  const raw = nodeLabel(node);
  const clause = annexClause(String(node.chunkId ?? ""));
  // 시행령 별표 1 행은 "원본 줄" 대신 호·목과 뜻으로: 별표 1 제5호 사목 ‘조제유류 모유 동등·우수 오인’
  const label = clause ? `${annexName(clause)}${annexTopic(clause) ? ` ‘${annexTopic(clause)}’` : ""}` : prettyLabel(raw);
  const title = typeof node.title === "string" && node.title ? node.title : titles?.get(String(node.chunkId ?? "")) ?? "";
  return title && title !== raw && (withDoc || PAGE_LABEL.test(raw.trim()) || RECORD_LABEL.test(raw.trim())) ? `「${title}」 ${label}` : label;
};
/** 마케팅 화면 이름: 쪽·행·사례 한 줄 단위 자료는 문서 이름만, 조문(제N조, 시행령 별표 1 호·목)은 문서 이름과 함께 (법무 화면은 nodeName으로 쪽까지) */
export const marketingName = (value: unknown, titles?: Map<string, string>): string => {
  const node = asObject(value);
  const raw = nodeLabel(node).trim();
  // 쪽 단위 자료와, 호·목을 풀 수 없는 별표 행("별표 1 / 원본 줄 207-208")은 문서 이름만 → 문서별로 묶인다
  if (PAGE_LABEL.test(raw) || RECORD_LABEL.test(raw) || (ROW_LABEL.test(raw) && !annexClause(String(node.chunkId ?? "")))) {
    const title = typeof node.title === "string" && node.title ? node.title : titles?.get(String(node.chunkId ?? "")) ?? "";
    return title ? `「${title}」` : "문서 자료";
  }
  return nodeName(node, titles, true);
};
/** 같은 이름은 한 줄로: ["「A」", "「A」", "제8조"] → ["「A」 2건", "제8조"] */
export const countNames = (names: string[]): string[] => {
  const counts = new Map<string, number>();
  names.forEach((name) => counts.set(name, (counts.get(name) ?? 0) + 1));
  return [...counts].map(([name, n]) => n > 1 ? `${name} ${n}건` : name);
};
export const reasonLabel: Record<string, string> = {
  LOW_RELEVANCE: "광고 문구와 관련이 적음", PRODUCT_CATEGORY_MISMATCH: "제품 분류와 맞지 않음", MISSING_PRODUCT_INFO: "판단에 필요한 제품 정보가 없음", CONDITION_NOT_MET: "조항의 적용 조건에 해당하지 않음", NOT_IN_FORCE: "기준일에 시행 중이 아님", DUPLICATE: "같은 내용의 근거가 이미 있음", OUT_OF_SLOTS: "근거 개수 한도를 넘음", NOT_RETAINED: "최종 근거 목록에 남지 않음", ORIGIN_NOT_SELECTED: "연결된 출발 조항이 근거로 뽑히지 않음", OUT_OF_SCOPE: "검색 범위에 해당하지 않음", SOURCE_UNVERIFIABLE: "원문을 확인할 수 없음", GRAPH_ERROR: "그래프 후보를 처리하지 못함", BEST_MATCH: "광고 문구와 가장 잘 맞음", GRAPH_LINKED: "그래프로 연결된 조항",
};
/** 법무 화면용 사유 문구 (코드 뜻: docs/백엔드/실시간_경로추적_진행기록_계약.md 사유 코드 표) */
export const legalReasonLabel: Record<string, string> = {
  LOW_RELEVANCE: "관련도 순위가 낮아 검토 대상에서 제외", PRODUCT_CATEGORY_MISMATCH: "적용 대상 제품 유형이 다름", MISSING_PRODUCT_INFO: "요건 판단에 필요한 제품 정보 부족", CONDITION_NOT_MET: "조문의 적용 요건 불충족", NOT_IN_FORCE: "기준일 현재 시행 중인 조문이 아님", DUPLICATE: "같은 취지의 근거가 이미 채택됨", OUT_OF_SLOTS: "근거 수 한도로 보고서에 싣지 않음", NOT_RETAINED: "최종 근거로 채택되지 않음, 구체 사유 미기록", ORIGIN_NOT_SELECTED: "출발 조문이 채택되지 않아 연결 조문도 함께 배제", OUT_OF_SCOPE: "검토 범위 밖의 자료", SOURCE_UNVERIFIABLE: "원문을 확인할 수 없어 채택 보류", GRAPH_ERROR: "시스템 오류로 확인하지 못함, 재확인 필요", BEST_MATCH: "광고 표현과 관련도가 가장 높음", GRAPH_LINKED: "채택 조문과 연결된 조문",
};
export function finalCandidates(events: RunEvent[]) {
  const states = new Map<string, { kind: string; label: string; reason: string }>();
  const titles = titleIndex(events);
  for (const event of [...events].sort((a, b) => a.seq - b.seq)) {
    if (event.kind !== "SELECTED" && event.kind !== "DROPPED") continue;
    const data = asObject(event.data), node = asObject(data.node), id = String(node.chunkId || "");
    if (id) states.set(id, { kind: event.kind, label: nodeName(node, titles), reason: reasonLabel[String(data.reason)] || "사유 기록 없음" });
  }
  return [...states.values()];
}
/** 조문 번호 부분 (예: "4c74…:A034:P002" → "제34조 제2항", "…:PG020:S0085" → "20쪽"). 시행령 별표 1 행은 호·목으로, 다른 별표 행은 "별표 N"까지만 */
const chunkPosition = (chunkId: string): string => {
  const parts = chunkId.split(":").slice(1);
  const page = parts.find((part) => /^PG\d+$/.test(part));
  if (page) return `${Number(page.slice(2))}쪽`;
  const names: Record<string, string> = { A: "조", P: "항", I: "호" };
  const out: string[] = [];
  const clause = annexClause(chunkId);
  if (clause) return `${annexName(clause)}${annexTopic(clause) ? ` ‘${annexTopic(clause)}’` : ""}`;
  const annex = /^B(\d+)$/.exec(parts[0] ?? "");
  if (annex) return `별표 ${Number(annex[1])}`;
  for (const part of parts) {
    const match = /^([API])(\d+)$/.exec(part);
    if (!match) return "";
    out.push(match[1] === "A" ? `제${Number(match[2])}조` : `제${Number(match[2])}${names[match[1]]}`);
  }
  return out.join(" ");
};
export interface ChunkNames { names: Map<string, string>; docTitles: Map<string, string>; /** 법무 화면이면 쪽 번호까지, 마케팅이면 쪽 단위 자료는 문서 이름만 */ showPages?: boolean }
/** 진행 기록에서 chunkId → 화면 이름, 문서 번호 → 문서 이름 */
export function chunkNames(events: RunEvent[]): ChunkNames {
  const titles = titleIndex(events);
  const names = new Map<string, string>();
  const docTitles = new Map<string, string>();
  for (const [id, title] of titles) docTitles.set(id.split(":")[0], title);
  const add = (value: unknown) => {
    const node = asObject(value);
    if (typeof node.chunkId === "string" && typeof node.label === "string" && node.label) names.set(node.chunkId, nodeName(node, titles, true));
  };
  for (const event of events) {
    const data = asObject(event.data);
    [data.node, data.from, data.to].forEach(add);
    [data.candidates, data.selected, data.nodes].forEach((list) => rows(list).forEach(add));
  }
  return { names, docTitles };
}
/** 후보 이름. 기록에 이름이 없으면 번호에서 조문 위치를 풀고, 그것도 안 되면 빈 문자열 */
export function chunkDisplayName(chunkId: string, known: ChunkNames): string {
  const title = known.docTitles.get(chunkId.split(":")[0]);
  if (!known.showPages && (/:PG\d+(?::|$)/.test(chunkId) || (/:B\d+:R\d+$/.test(chunkId) && !annexClause(chunkId)))) return title ? `「${title}」` : "";
  const named = known.names.get(chunkId);
  // 12/29: 쪽을 숨기는 화면(마케팅)은 사례 모음 파일의 사례 번호도 숨긴다
  if (named) return known.showPages ? named : withoutPageNo(named);
  const position = chunkPosition(chunkId);
  return position ? (title ? `「${title}」 ${position}` : position) : title ? `「${title}」` : "";
}
/** 마케팅: 이름 속 쪽 번호와 사례 모음 파일의 사례 번호를 뺀다 ("「규격」 130쪽" → "「규격」") */
export const withoutPageNo = (name: string): string => name.replace(/(?:^|\s)\d+(?:쪽|번 사례)/g, "").trim();
/** 마케팅: 펼친 목록에서 쪽 번호와 사례 번호를 빼고, 같은 이름은 한 줄로 묶어 "「문서」 5곳"처럼 보여 준다 (12/29, 12/24 쪽 표시 통일을 마케팅만 바꿈) */
export const mergePages = (names: string[]): string[] => {
  const counts = new Map<string, number>();
  for (const name of names) {
    const key = withoutPageNo(name);
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  return [...counts].map(([name, count]) => count > 1 ? `${name} ${count}곳` : name);
};
