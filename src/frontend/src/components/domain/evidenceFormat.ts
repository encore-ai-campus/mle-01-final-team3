import type { EvidenceHierarchy } from "../../api/reviewFlowTypes";
import { prettyLabel, prettyText } from "../../api/runEvents";
import { annexClause, annexName, annexTopic } from "../../api/annex1Rows";

/** 근거 위치 이름: 시행령 별표 1 행이면 "별표 1 제5호 사목"(withTopic이면 뜻도), 아니면 검색 이름표를 읽기 쉽게 */
export function evidencePlace(source: string, chunkId?: string | null, withTopic = false): string {
  const clause = chunkId ? annexClause(chunkId) : null;
  if (!clause) return prettyLabel(source);
  const topic = withTopic ? annexTopic(clause) : "";
  return topic ? `${annexName(clause)} ‘${topic}’` : annexName(clause);
}

/** 소속 계층 이름들 → "시행령 › 별표 1 › 18~19행". 앞 이름과 겹치는 앞부분은 떼고, 같은 이름은 한 번만 쓴다 */
export function hierarchyTrail(hierarchy: EvidenceHierarchy): string[] {
  const full: string[] = [];
  const trail: string[] = [];
  for (const node of hierarchy.nodes) {
    const label = prettyLabel(node.label);
    const parent = full.filter((prev) => label.startsWith(`${prev} `)).sort((a, b) => b.length - a.length)[0];
    const name = parent ? label.slice(parent.length + 1) : label;
    full.push(label);
    if (name && !trail.includes(name)) trail.push(name);
  }
  return trail;
}

/** 사례 한 건: 보도 날짜 "(2024.11.04. 보도)"는 떼어 뒤에 작게 붙인다 */
export function splitCaseDate(text: string): { body: string; date: string } {
  const match = /\s*\((\d{4}\.\s?\d{1,2}\.\s?\d{1,2}\.?)\s*보도\)\s*$/.exec(text) ?? /\s*\((\d{4}\.\s?\d{1,2}\.\s?\d{1,2}\.?)\s*보도\)/.exec(text);
  if (!match) return { body: text, date: "" };
  return { body: (text.slice(0, match.index) + text.slice(match.index + match[0].length)).trim(), date: match[1].replace(/\.$/, "").replace(/\s/g, "") };
}
/** 원문 추출 때 생긴 것으로 확인된 띄어쓰기 오류만 고친다 (예: 시행령 별표 1의 "표 시ㆍ광고", 원문 자료에 53곳).
 *  일반 규칙으로 붙이면 "제7조 및"처럼 맞는 띄어쓰기까지 붙여 버려서, 확인된 것만 목록으로 둔다 */
const SPACING_FIXES: [RegExp, string][] = [[/표 시(\s*[ㆍ·]\s*광고)/g, "표시$1"]];
export const cleanLawText = (text: string): string => SPACING_FIXES.reduce((out, [pattern, fix]) => out.replace(pattern, fix), text);
/** AI 판단 문장에 섞인 검색 이름표("별표 1 / 원본 줄 18-19")를 근거 칸과 같은 이름("「시행령」 별표 1 18~19행")으로 바꾼다 */
export function readableReason(reason: string, evidence: { label: string; source?: string | null; chunkId?: string | null }[]): string {
  let out = reason;
  for (const item of evidence) {
    if (!item.source || !item.label) continue;
    const name = `「${item.label}」 ${evidencePlace(item.source, item.chunkId)}`;
    out = out.split(`'${item.source}'`).join(name).split(item.source).join(name);
  }
  return prettyText(out);
}
/** 사례 위치: 내부 번호(…:PG045:S0114)에서 쪽만 꺼낸다 → "45쪽" */
export function casePage(caseRef?: string | null): string {
  const page = /:PG(\d+)(?::|$)/.exec(caseRef ?? "");
  return page ? `${Number(page[1])}쪽` : "";
}
/** 이미지 쪽을 글자로 읽은(OCR) 깨진 요약인지: 한 줄에 한두 단어씩 끊긴 줄이 많으면 문장이 아니다 */
export function isBrokenOcr(text: string): boolean {
  const lines = text.split("\n").map((line) => line.trim()).filter(Boolean);
  if (lines.length < 12) return false;
  const average = lines.reduce((sum, line) => sum + line.length, 0) / lines.length;
  return average <= 6;
}
