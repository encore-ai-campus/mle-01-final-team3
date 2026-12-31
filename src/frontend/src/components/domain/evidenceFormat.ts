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

/** 소속 계층 이름들 → "시행령 › 별표 1". 앞 이름과 겹치는 앞부분은 떼고, 같은 이름은 한 번만 쓴다 */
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
/** 원문 추출 때 생긴 것으로 확인된 띄어쓰기 오류만 고친다 (예: 시행령 별표 1의 "표 시ㆍ광고").
 *  일반 규칙으로 붙이면 "제7조 및"처럼 맞는 띄어쓰기까지 붙여 버려서, 확인된 것만 목록으로 둔다.
 *  12/23 새 청킹 자료에서 확인해 넓힘: "표 시 된", "표 시 대상", "표 시 량", "• 표 시 :", "광 고물", "표 시ㆍ광 고 가", "공 정거래위원회 는" */
const SPACING_FIXES: [RegExp, string][] = [
  [/표 시 (된|량)/g, "표시$1"],
  [/표 시(?=\s*(?:[ㆍ·:]|대상))/g, "표시"],
  [/광 고(?=\s*[ㆍ·:]|물)/g, "광고"],
  [/([ㆍ·]\s*)광 고 가/g, "$1광고가"],
  [/공 정(?=거래위원회|하고)/g, "공정"],
  [/공정거래위원회 는/g, "공정거래위원회는"],
];
export const cleanLawText = (text: string): string => SPACING_FIXES.reduce((out, [pattern, fix]) => out.replace(pattern, fix), text);
/** AI 판단 문장에 섞인 검색 이름표("별표 1 / 원본 줄 18-19")를 근거 칸과 같은 이름("「시행령」 별표 1", 원본 줄 번호는 뺀다)으로 바꾼다 */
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

export interface CaseField { label: string; value: string; quotes: string[] }
const CASE_LABELS: Record<string, string> = { 광고매체: "광고 매체", 부당한광고문구: "부당한 광고 문구", 행정처분: "행정처분" };
const oneLine = (text: string) => text.replace(/\s+/g, " ").trim();
/** 판단 안내서 사례 쪽("02 의약품 오인 광고 / • 광고 매체 : 온라인 / • 부당한 광고 문구 - … / • 행정처분 : …")을 이름표 붙은 칸으로 나눈다.
 *  이 형식이 아니면 null (원래대로 표시). 쪽 머리·바닥글("안내서 l 33", "30 l 식품의약품안전처 …")과 앞쪽 ※ 안내는 뺀다 */
/** 식품안전나라 행정처분 기록(위반사례 JSON 한 줄, 새 청킹 "record N"): 판단에 필요한 칸만 이름표를 붙여 보여 준다.
 *  주소·전화·대표자 같은 칸은 광고 판단과 상관없어 뺀다. JSON이 아니거나 아는 칸이 없으면 null */
const RECORD_FIELDS: [string, string][] = [["VILTCN", "위반 내용"], ["DSPSCN", "처분"], ["LAWORD_CD_NM", "근거 법령"], ["DSPS_DCSNDT", "처분일"], ["INDUTY_CD_NM", "업종"]];
const dotDay = (value: string) => /^\d{8}$/.test(value) ? `${value.slice(0, 4)}.${value.slice(4, 6)}.${value.slice(6)}` : value;
export function recordCaseFields(text: string): CaseField[] | null {
  if (!text.trim().startsWith("{")) return null;
  let row: Record<string, unknown>;
  try { row = JSON.parse(text) as Record<string, unknown>; } catch { return null; }
  if (!row || typeof row !== "object" || Array.isArray(row)) return null;
  const fields: CaseField[] = [];
  for (const [key, label] of RECORD_FIELDS) {
    const raw = typeof row[key] === "string" ? (row[key] as string).trim() : "";
    if (!raw || raw === "-") continue;
    // "(20240730)시설물 전부 멸실" → "시설물 전부 멸실 (2024.07.30 위반)"
    const value = key === "VILTCN" ? raw.replace(/^\((\d{8})\)\s*(.*)$/, (_, day: string, rest: string) => `${rest} (${dotDay(day)} 위반)`) : dotDay(raw);
    fields.push({ label, value, quotes: [] });
  }
  if (!fields.length && typeof row.DSPS_TYPECD_NM === "string") fields.push({ label: "처분", value: row.DSPS_TYPECD_NM, quotes: [] });
  return fields.length ? fields : null;
}
export function caseFields(text: string): CaseField[] | null {
  if (!/광\s*고\s*매\s*체\s*[:：]/.test(text)) return null;
  const lines = text.split("\n").filter((line) => !/^\s*(\d+\s+[l|ㅣ]\s+.+|.+\s[l|ㅣ]\s+\d+)\s*$/.test(line) && !/^\s*※/.test(line));
  const parts = lines.join("\n").split(/\s*[•○●◯]\s*/);
  const fields: CaseField[] = [];
  const heading = parts.shift() ?? "";
  const kind = heading.match(/(?:^|\n)\s*\d{2}\s+([\s\S]+)$/);
  if (kind) fields.push({ label: "부당 광고 유형", value: oneLine(kind[1]), quotes: [] });
  for (const part of parts) {
    const match = part.match(/^([^:：\n-]{2,15}?)\s*(?:[:：]\s*([\s\S]*)|\n\s*(-[\s\S]*))$/);
    if (!match) continue;
    const label = CASE_LABELS[match[1].replace(/\s+/g, "")] ?? oneLine(match[1]);
    const quotes = match[3] ? match[3].split(/(?:^|\n)\s*-\s*/).map(oneLine).filter(Boolean) : [];
    fields.push({ label, value: match[2] ? oneLine(match[2]) : "", quotes });
  }
  return fields.some((field) => field.label === "광고 매체") ? fields : null;
}

/** 걸린 표현 (12/31 팀 결정): 판단 근거 글에서 작은따옴표로 감싼 표현이 광고 문구에 그대로 있을 때만 칠한다.
 *  따옴표가 없거나, 광고 문구 전체를 감쌌으면 칠하지 않는다 (모델이 걸린 부분을 따로 내보내지 않아 글에서 찾는다) */
export function violationPhrases(reasons: string[], text: string): string[] {
  const whole = text.replace(/\s+/g, " ").trim();
  const found = new Set<string>();
  for (const reason of reasons) {
    for (const match of reason.matchAll(/['‘]([^'‘’\n]{2,80})['’]/g)) {
      const phrase = match[1].trim();
      if (phrase && text.includes(phrase) && phrase.replace(/\s+/g, " ") !== whole) found.add(phrase);
    }
  }
  return [...found];
}

/** 원문 표 칸에서 단어 중간에 끊긴 줄("광\n  고:")은 붙이고, 다음 줄이 항목 번호(가. 1. ①)로 시작하면 띄운다 (12/31, PDF _one_line과 같음) */
export function joinWrappedLines(text: string): string {
  return text.split("\n").map((line) => line.trim()).filter(Boolean)
    .reduce((out, line) => (!out ? line : out + (/^(?:\d+\.|[가-하]\.|[①-⑳]|[-•ㆍ]|\(\d+\))/.test(line) ? " " : "") + line), "")
    .replace(/ {2,}/g, " ");
}
/** 판단 근거 맨 앞의 「광고 문구 전체」: 는 바로 위 광고 문구와 같아서 뗀다 (12/31, PDF _without_copy와 같음) */
export function withoutCopyPrefix(reason: string, copy: string): string {
  const match = /^\s*「([^」]*)」\s*[:：]?\s*/.exec(reason);
  return match && match[1].trim() === copy.trim() && reason.slice(match[0].length).trim() ? reason.slice(match[0].length) : reason;
}
