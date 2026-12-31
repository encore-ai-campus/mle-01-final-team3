import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ReactFlow, Background, Controls, Handle, Position, getViewportForBounds, type NodeProps, type Node, type OnNodesChange, type ReactFlowInstance } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Icon } from "../ui/Icon";
import { buildTraceGraph, COLUMN_GAP, isGraphStep, REPLAY_STEP_MS, ROW_GAP, violationName, type TraceNodeData } from "./traceGraph";
import type { ReviewFlowApi } from "../../api/reviewFlowApi";
import { asObject, legalReasonLabel, mergePages, nodeName, withoutPageNo, prettyText, reasonLabel, rows, titleIndex, type RunEvent } from "../../api/runEvents";
import type { EvidenceHierarchy } from "../../api/reviewFlowTypes";
import { isGuardrailCode } from "../../api/errors";

type StepCode = "ACCEPTED" | "QUERY_EXPANDED" | "CANDIDATES_FOUND" | "LEGAL_TRACE" | "EVIDENCE_SELECTED" | "JUDGING";
const steps: [StepCode, string][] = [
  ["ACCEPTED", "심의 작업 접수"], ["QUERY_EXPANDED", "검색어 확장"],
  ["CANDIDATES_FOUND", "후보 근거 검색"], ["LEGAL_TRACE", "법령 탐색"],
  ["EVIDENCE_SELECTED", "근거 확정"], ["JUDGING", "AI 판정"],
];
const stepIndex = (event: RunEvent) => steps.findIndex(([code]) => code === event.step || (code === "JUDGING" && event.step === "JUDGED"));
const relationText: Record<string, string> = { DEFINED_BY: "연결 조항", REFERENCES: "인용 조항", PART_OF: "상위 조항" };
/** 법무 화면 용어: 단계 이름·조문 관계 */
const legalStepTitle: Record<StepCode, string> = { ACCEPTED: "검토 접수", QUERY_EXPANDED: "검색어 정리", CANDIDATES_FOUND: "관련 법령·사례 조사", LEGAL_TRACE: "조문 검토", EVIDENCE_SELECTED: "적용 법조 확정", JUDGING: "판단" };
const legalRelationText: Record<string, string> = { DEFINED_BY: "대응 조문", REFERENCES: "인용 조문", PART_OF: "상위 조문" };
/** 받침 확인 (한글 끝 글자, 숫자는 읽는 소리 기준). 받침이 ㄹ이면 "ㄹ" */
const finalSound = (word: string): "none" | "rieul" | "other" => {
  const last = word.trim().replace(/[)」』'"’”\]]+$/, "").slice(-1);
  const code = last.charCodeAt(0) - 0xac00;
  if (code >= 0 && code <= 11171) { const jong = code % 28; return jong === 0 ? "none" : jong === 8 ? "rieul" : "other"; }
  if (/[0-9]/.test(last)) return "136780".includes(last) ? (last === "1" || last === "7" || last === "8" ? "rieul" : "other") : "none";
  return "none";
};
const eunNeun = (word: string) => `${word}${finalSound(word) === "none" ? "는" : "은"}`;
const eulReul = (word: string) => `${word}${finalSound(word) === "none" ? "를" : "을"}`;
const euroRo = (word: string) => `${word}${finalSound(word) === "other" ? "으로" : "로"}`;
type Titles = Map<string, string>;
const detailOf = (data: Record<string, unknown>) => typeof data.detail === "string" && data.detail ? `, ${prettyText(data.detail)}` : "";
/** 사유는 괄호 안에: "제8조 제외 (광고 문구와 관련이 적음, 세부 설명)" */
const why = (reason: string, data: Record<string, unknown> = {}) => ` (${reason}${detailOf(data)})`;
/** 법령 탐색 한 줄 (마케팅: 쉬운 말, 법무: 법무 용어) */
const traceLine = (event: RunEvent, legal: boolean, titles: Titles): string => {
  const data = asObject(event.data);
  const name = (value: unknown) => nodeName(value, titles);
  if (legal) {
    if (event.kind === "LOOKING") return `${nodeName(data.node, titles, true)}의 연결 조문 조회`;
    if (event.kind === "HOP") return `${name(data.from)}의 ${legalRelationText[String(data.relation)] ?? "연결 조문"} ${name(data.to)} 확인`;
    if (event.kind === "EXAMINING") return `${name(data.node)} 적용 여부 검토`;
    if (event.kind === "DROPPED") return `${name(data.node)} 배제${why(legalReasonLabel[String(data.reason)] ?? "기타 사유", data)}`;
    if (event.kind === "SELECTED") return `${name(data.node)} 채택${why(legalReasonLabel[String(data.reason)] ?? "최종 근거")}`;
    if (event.kind === "FOUND") return `후보 ${rows(data.nodes).length}건 발견`;
    return "";
  }
  // 마케팅도 법무와 같은 이름 형식 (12/24): 문서 이름이 아니라 조문 단위로
  const mName = (value: unknown) => nodeName(value, titles);
  if (event.kind === "LOOKING") return `${nodeName(data.node, titles, true)}에서 찾는 중`;
  if (event.kind === "HOP") return `${mName(data.from)}에서 ${relationText[String(data.relation)] ?? "연결된 조항"} ${euroRo(mName(data.to))} 이동`;
  if (event.kind === "EXAMINING") return `${mName(data.node)} 검토 중`;
  if (event.kind === "DROPPED") return `${eunNeun(mName(data.node))} 제외${why(reasonLabel[String(data.reason)] ?? "기타 사유", data)}`;
  if (event.kind === "SELECTED") return `${eulReul(mName(data.node))} 근거로 선택`;
  if (event.kind === "FOUND") return `후보 ${rows(data.nodes).length}개 발견`;
  return "";
};
/** 탐색 줄에 거의 매 줄 나오는 법령 이름은 줄여 쓴다 (목록 아래에 원래 이름을 한 번 적는다) */
const LAW_SHORT: [RegExp, string][] = [
  [/「식품 등의 표시[ㆍ·]\s*광고에 관한 법률 시행령」/g, "식품표시광고법 시행령"],
  [/「식품 등의 표시[ㆍ·]\s*광고에 관한 법률 시행규칙」/g, "식품표시광고법 시행규칙"],
  [/「식품 등의 표시[ㆍ·]\s*광고에 관한 법률」/g, "식품표시광고법"],
];
export const LAW_SHORT_NOTE = "식품표시광고법: 「식품 등의 표시ㆍ광고에 관한 법률」";
/** 마케팅: 사유 설명 속 원본 행 번호("별표 1 20~28행에서 그래프로 연결된 후보")는 뺀다. 출발 조항은 바로 앞 이동 줄에 이미 나온다 */
const tidyLine = (text: string, legal: boolean) => {
  const short = LAW_SHORT.reduce((out, [pattern, name]) => out.replace(pattern, name), text);
  // 마케팅: 쪽, 사례 번호도 뺀다 (12/29). 묶음 목록은 그 뒤 mergePages가 같은 이름을 "N곳"으로 묶는다
  return legal ? short : withoutPageNo(short.replace(/(?:별표 \d+ )?\d+(?:~\d+)?행에서 그래프로/g, "그래프로"));
};
/** 탐색 줄 속 문서 이름(「…」, 식품표시광고법·시행령·시행규칙)만 연하게 그린다. 조문·사유가 먼저 눈에 들어오도록 */
const DOC_NAME = /(「[^」]*」|식품표시광고법(?: 시행령| 시행규칙)?)/;
const withDocNames = (text: string) => text.split(DOC_NAME).map((part, index) => index % 2 ? <span key={index} className="trace-doc">{part}</span> : part);
/** 같은 종류가 이만큼 연달아 나오면 한 줄로 묶는다 */
const GROUP_MIN = 3;
/** note: 줄 끝에 연하게 붙는 설명 */
/** sections: 펼친 목록을 제목 붙은 묶음으로 나눌 때 (선택 묶음: 어디서 온 근거인지) */
/** badge: 줄 옆 작은 태그 (예: "3건 남음"). 가운뎃점으로 잇지 않는다 (12/29) */
type TraceItem = { key: string; text: string; kind?: string; names?: string[]; note?: string; badge?: string; sections?: { title: string; names: string[] }[] };
const idOf = (event: RunEvent) => String(asObject(asObject(event.data).node).chunkId ?? "");
/** 묶을 수 있는 줄끼리 같은 값 (검토 중끼리, 같은 사유의 제외끼리, 선택끼리) */
const groupKey = (event: RunEvent) => {
  const reason = String(asObject(event.data).reason ?? "");
  return event.kind === "EXAMINING" ? "E" : event.kind === "DROPPED" ? `D:${reason}` : event.kind === "SELECTED" ? "S" : "";
};
/** 법령 탐색 줄: 같은 종류가 연달아 3개 이상이면 "후보 30건 검토"처럼 한 줄로 묶고, 펼치면 이름을 보여 준다.
 * 숫자 흐름이 이어지게 쓴다: 30건 검토 → 28건 제외 · 2건 남음 → 상위 밖 필수 3건 추가 → 7건 선택 (상위 2 · 밖 3 · 연결 2) */
const traceItems = (events: RunEvent[], legal: boolean, titles: Titles): TraceItem[] => {
  const list = events.filter((event) => event.step === "LEGAL_TRACE");
  const kinds = kindIndex(events);
  const items: TraceItem[] = [];
  const top = shownCount(events);
  const shown = shownIds(events);
  const droppedIds = new Set(list.filter((event) => event.kind === "DROPPED").map(idOf));
  const outsideAll = outsideSelections(events);
  const linkedIds = new Set(outsideAll.filter((row) => row.linked).map((row) => String(row.item.chunkId ?? "")));
  // 상위 후보 목록 밖에서 규칙으로 넣은 조항: 그래프 탐색(찾는 중·이동)이 시작되기 전, 없으면 선택 줄 바로 앞에 한 줄 알린다
  const outside = outsideAll.filter((row) => !row.linked);
  let noted = outside.length === 0;
  const listNames = (nodes: unknown[]) => nodes.map((node) => nodeName(node, titles, true));
  let examined: RunEvent[] = [];
  for (let start = 0; start < list.length;) {
    if (!noted && ["SELECTED", "LOOKING", "HOP"].includes(String(list[start].kind))) {
      noted = true;
      items.push({ key: `outside:${list[start].seq}`, ...outsideNote(outside, top, legal) });
    }
    const key = groupKey(list[start]);
    let end = start + 1;
    while (key && end < list.length && groupKey(list[end]) === key) end++;
    const run = list.slice(start, end);
    if (key && run.length >= GROUP_MIN) {
      const first = run[0], n = run.length, reason = String(asObject(first.data).reason ?? "");
      // 모두 사례면 "사례", 모두 법령이면 "법령"을 앞에 붙인다
      const groupKinds = new Set(run.map((event) => kinds.get(idOf(event)) ?? ""));
      const what = groupKinds.size === 1 ? ({ CASE: "사례 ", LAW: "법령 " } as Record<string, string>)[[...groupKinds][0]] ?? "" : "";
      const text = first.kind === "EXAMINING" ? (legal ? `${what}후보 ${n}건 적용 여부 검토` : `${what}후보 ${n}건 검토`)
        : first.kind === "DROPPED" ? (legal ? `${what}${n}건 배제${why(legalReasonLabel[reason] ?? "기타 사유")}` : `${what}${n}건 제외${why(reasonLabel[reason] ?? "기타 사유")}`)
        : legal ? `${what}${n}건 채택` : `${what}${n}건 근거로 선택`;
      let sections: TraceItem["sections"];
      let badge: string | undefined;
      // 법무는 쪽까지 하나씩 (12/24 형식 통일). 마케팅은 끝에서 mergePages로 묶는다 (12/29)
      let names = run.map((event) => {
        const data = asObject(event.data);
        // 펼친 목록은 어느 문서인지 알 수 있게 문서 이름을 늘 붙인다 (별표·조문 번호는 문서마다 겹친다)
        const name = nodeName(data.node, titles, true);
        if (event.kind === "DROPPED") return detailOf(data) ? `${name} (${detailOf(data).slice(2)})` : name;
        if (event.kind === "SELECTED") return `${name}${why(legal ? legalReasonLabel[String(data.reason)] ?? "최종 근거" : reasonLabel[String(data.reason)] ?? "최종 근거")}`;
        return name;
      });
      if (first.kind === "EXAMINING") examined = run;
      // 검토 바로 뒤의 제외 묶음: 남은 건수를 붙이고, 펼치면 남은 것만 보여 준다 (제외한 것은 앞의 검토 묶음에 다 있다)
      if (first.kind === "DROPPED" && examined.length) {
        const remaining = examined.filter((event) => !droppedIds.has(idOf(event)));
        if (remaining.length) {
          badge = `${remaining.length}건 남음`;
          names = listNames(remaining.map((event) => asObject(event.data).node));
        }
        examined = [];
      }
      // 선택 묶음: 어디서 온 근거인지 건수로 나눠 적는다 (둘 이상으로 나뉠 때만)
      if (first.kind === "SELECTED") {
        // 펼친 상자를 어디서 온 근거인지로 나눈다. 제목은 앞 줄들과 같은 말로: "2건 남음" · "꼭 확인할 3건 추가" · "연결 조항으로 이동"
        const groups = [
          [legal ? `관련도 상위 ${top}건 중 남은 조문` : `상위 ${top}건에서 남은 조항`, run.filter((event) => shown.has(idOf(event)))],
          [legal ? "규칙상 필수 조문" : "규칙으로 꼭 확인한 조항", run.filter((event) => !shown.has(idOf(event)) && !linkedIds.has(idOf(event)))],
          [legal ? "채택 조문과 연결된 조문" : "그래프로 연결된 조항", run.filter((event) => linkedIds.has(idOf(event)))],
        ] as const;
        const filled = groups.filter(([, list]) => list.length > 0);
        if (filled.length > 1) sections = filled.map(([label, list]) => ({ title: `${label} ${list.length}건`, names: listNames(list.map((event) => asObject(event.data).node)) }));
      }
      items.push({ key: `group:${first.seq}`, text, kind: first.kind, names, sections, badge });
    } else {
      for (const event of run) { const text = traceLine(event, legal, titles); if (text) items.push({ key: String(event.seq), text }); }
    }
    start = end;
  }
  const tidyNames = (names: string[]) => { const tidy = names.map((name) => tidyLine(name, legal)); return legal ? tidy : mergePages(tidy); };
  return items.map((item) => ({ ...item, text: tidyLine(item.text, legal), names: item.names && tidyNames(item.names), sections: item.sections?.map((section) => ({ ...section, names: tidyNames(section.names) })) }));
};
/** chunkId → LAW·CASE (후보 검색·근거 확정 기록에서) */
const kindIndex = (events: RunEvent[]) => {
  const kinds = new Map<string, string>();
  for (const event of events) {
    const data = asObject(event.data);
    if (event.step === "CANDIDATES_FOUND") rows(data.candidates).forEach((item) => kinds.set(String(item.chunkId ?? ""), data.target === "CASE" ? "CASE" : String(item.kind ?? "LAW")));
    if (event.step === "EVIDENCE_SELECTED") rows(data.selected).forEach((item) => kinds.set(String(item.chunkId ?? ""), String(item.kind ?? "LAW")));
  }
  return kinds;
};
/** 화면 후보 목록(점수 상위 몇 건)에 들어 있던 조항 */
const shownIds = (events: RunEvent[]) => new Set(events.filter((event) => event.step === "CANDIDATES_FOUND")
  .flatMap((event) => rows(asObject(event.data).candidates).map((item) => String(item.chunkId ?? ""))));
/** 화면 후보 목록 한 칸의 크기 (법령·사례 중 큰 쪽, 보통 30) */
const shownCount = (events: RunEvent[]) => Math.max(0, ...events.filter((event) => event.step === "CANDIDATES_FOUND")
  .map((event) => rows(asObject(event.data).candidates).length));
type Outside = { item: Record<string, unknown>; kind: "LAW" | "CASE"; linked: boolean };
/** 최종 근거 중 화면 후보 목록에 없던 것: 점수 순위가 목록 밖이던 후보, 또는 그래프로 이어 붙인 연결 조항 */
const outsideSelections = (events: RunEvent[]): Outside[] => {
  const shown = shownIds(events);
  const kinds = kindIndex(events);
  const found = new Map<string, Outside>();
  for (const event of events) {
    const data = asObject(event.data);
    const picked = event.step === "LEGAL_TRACE" && event.kind === "SELECTED" ? [{ node: asObject(data.node), linked: data.reason === "GRAPH_LINKED" }]
      : event.step === "EVIDENCE_SELECTED" ? rows(data.selected).map((node) => ({ node, linked: node.rule === "graph" })) : [];
    for (const { node, linked } of picked) {
      const id = String(node.chunkId ?? "");
      if (!id || shown.has(id)) continue;
      const before = found.get(id);
      const kind = (kinds.get(id) ?? node.kind) === "CASE" ? "CASE" : "LAW";
      found.set(id, { item: { ...before?.item, ...node }, kind, linked: Boolean(before?.linked || linked) });
    }
  }
  return [...found.values()];
};
const kindCounts = (list: Outside[]) => [["LAW", "법령"], ["CASE", "사례"]]
  .map(([kind, word]) => [word, list.filter((row) => row.kind === kind).length] as const)
  .filter(([, n]) => n > 0).map(([word, n]) => `${word} ${n}건`).join(", ");
/** "상위 후보 목록(30건) 밖에서 조건을 통과한 법령 6건 찾음" */
const outsideNote = (list: Outside[], top: number, legal: boolean) => legal
  ? { text: `관련도 상위 ${top}건 외 필수 ${kindCounts(list)} 추가`, note: "관련도만으로는 핵심 조문이 누락될 수 있어 규칙으로 포함" }
  : { text: `상위 ${top}건 밖에서 꼭 확인할 ${kindCounts(list)} 추가`, note: "점수만으로는 핵심 조항이 빠질 수 있어 규칙으로 넣음" };
/** 점수 상위 후보 이름 (같은 조문은 한 번만). 마케팅은 쪽, 사례 번호를 빼서 같은 문서를 한 번만 (12/29) */
const topCandidates = (items: Record<string, unknown>[], titles: Titles, legal: boolean, n = 3) => {
  const names: string[] = [];
  for (const item of [...items].sort((a, b) => Number(b.score ?? 0) - Number(a.score ?? 0))) {
    const full = nodeName(item, titles, true);
    const name = legal ? full : withoutPageNo(full);
    if (!names.includes(name)) names.push(name);
    if (names.length >= n) break;
  }
  return names;
};
/** 근거 확정 칸 줄: 법무는 하나씩, 마케팅은 종류별로 같은 문서를 묶는다 */
const selectedRows = (selected: Record<string, unknown>[], titles: Titles, legal: boolean) => {
  const rows = selected.map((item) => ({ kind: String(item.kind ?? ""), name: nodeName(item, titles, true) }));
  if (legal) return rows;
  return (["LAW", "CASE"] as const).flatMap((kind) => {
    const names = rows.filter((row) => (row.kind === "CASE") === (kind === "CASE")).map((row) => row.name);
    return mergePages(names).map((name) => ({ kind, name }));
  });
};
/** 근거 검토표: 최종 채택한 근거만, 판정 인용 → 직접 검색 → 연결 조문 순 (배제 후보는 검토 과정에 건수로 남는다) */
const reviewTable = (events: RunEvent[], titles: Titles) => {
  const states = new Map<string, { label: string; adopted: boolean; linked: boolean }>();
  const cited = new Set<string>();
  const kinds = kindIndex(events);
  for (const event of events) {
    const data = asObject(event.data);
    if (event.step === "LEGAL_TRACE" && (event.kind === "SELECTED" || event.kind === "DROPPED")) {
      const node = asObject(data.node), id = String(node.chunkId || "");
      if (id) states.set(id, { label: nodeName(node, titles, true), adopted: event.kind === "SELECTED", linked: data.reason === "GRAPH_LINKED" });
    }
    if (event.step === "EVIDENCE_SELECTED") for (const item of rows(data.selected)) {
      const id = String(item.chunkId || "");
      if (id && !states.get(id)?.adopted) states.set(id, { label: nodeName(item, titles, true), adopted: true, linked: false });
    }
    if (event.step === "JUDGED" && Array.isArray(data.citedIds)) data.citedIds.forEach((id) => { if (typeof id === "string") cited.add(id); });
  }
  return [...states.entries()].filter(([, row]) => row.adopted)
    .map(([id, row]) => ({ ...row, id, isCase: kinds.get(id) === "CASE", cited: cited.has(id) }))
    .sort((a, b) => Number(b.cited) - Number(a.cited) || Number(a.linked) - Number(b.linked));
};
/** 후보 목록 요약: 문서별 건수 ("「건강기능식품의 기준 및 규격」 24건, 「시행령」 3건") */
const candidateNames = (items: Record<string, unknown>[], titles: Titles): string[] => items.map((item) => {
  const title = (typeof item.title === "string" && item.title) || titles.get(String(item.chunkId ?? "")) || "";
  return title ? `「${title}」` : nodeName(item, titles);
});
/** 후보 패널 한 묶음: 굵은 제목 + 연한 설명, 그 아래 이름을 건수 많은 순 태그로. 태그 건수를 더하면 제목 건수가 된다 */
/** 후보 패널 태그는 이만큼만 먼저 보여 주고 나머지는 접는다 (12/29) */
const CHIPS_SHOWN = 5;
function PanelGroup({ title, note, names }: { title: string; note?: string; names: string[] }) {
  const [all, setAll] = useState(false);
  const counts = new Map<string, number>();
  names.forEach((name) => counts.set(name, (counts.get(name) ?? 0) + 1));
  const tags = [...counts].sort((a, b) => b[1] - a[1]);
  const hidden = tags.length - CHIPS_SHOWN;
  return <section className="trace-group">
    <b>{title}</b>{note ? <span className="trace-group__note">{note}</span> : null}
    <ul className="trace-chips">{(all ? tags : tags.slice(0, CHIPS_SHOWN)).map(([name, n]) => {
      const full = name.replace(/「([^」]*)」/g, "$1");
      const short = LAW_SHORT.reduce((out, [pattern, word]) => out.replace(pattern, word), name).replace(/「([^」]*)」/g, "$1");
      // 1건은 개수를 붙이지 않는다 (문서마다 1건이면 의미가 없음, 12/29)
      return <li key={name}><span className="trace-chip" title={short !== full ? full : undefined}>{short}</span>{n > 1 ? <em>{n}건</em> : null}</li>;
    })}</ul>
    {hidden > 0 ? <button type="button" className="trace-toggle trace-toggle--inline" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "접기" : `외 ${hidden}개 문서`}</button> : null}
  </section>;
}
const judgedText = (event: RunEvent): string => {
  const data = asObject(event.data);
  if (event.status === "FAILED" || event.status === "SKIPPED") return "AI 판정 실패";
  const code = typeof data.violationCode === "string" ? data.violationCode : "";
  if (data.decision === "UNSUITABLE") return `부적합 의심${code ? `, 위반 유형 ${code}${violationName(code) ? `(${violationName(code)})` : ""}` : ""}`;
  return data.decision === "SUITABLE" ? "적합" : "판정 완료";
};
const phaseOf = (index: number) => index < 3 ? "근거 검색" : index === 3 ? "법령 탐색" : "AI 판정";
const toTime = (value: string) => { const time = Date.parse(value); return Number.isNaN(time) ? null : time; };

export function InferenceTrace({ reviewFlow, runId, mode, adCopy = "광고 문구", finished = false, errorCode, onOpenLaw }: { reviewFlow: ReviewFlowApi; runId: string; mode: "marketing" | "legal"; adCopy?: string; /** 예전 호출 호환용 (그래프는 진행 기록만 씀) */ hierarchies?: EvidenceHierarchy[]; /** 화면이 실행 종료(성공·실패)를 이미 알면 true */ finished?: boolean; /** 실패한 실행의 오류 코드. GUARDRAIL_*면 입력 확인 단계에서 멈춘 것으로 보여 준다 */ errorCode?: string | null; /** 근거 검토표의 법령을 누르면 부른다 (법무, 원문 팝업) */ onOpenLaw?: (chunkId: string) => void }) {
  const [received, setReceived] = useState<RunEvent[]>([]);
  // 에이전트는 탐색 기록을 끝난 뒤 한꺼번에 보내므로, 심의 중에 연 화면은 한 칸씩 차례로 재생한다
  const [shown, setShown] = useState(0);
  const [live, setLive] = useState(false);
  const [runStatus, setRunStatus] = useState<string>("");
  const [error, setError] = useState("");
  const [stopped, setStopped] = useState(false);
  useEffect(() => {
    let active = true, afterSeq = 0, first = true;
    let timer: number | undefined;
    setReceived([]); setShown(0); setLive(false); setError(""); setStopped(false); setRunStatus("");
    const poll = async () => {
      try {
        const response = await reviewFlow.getRunEvents(runId, afterSeq);
        if (!active) return;
        afterSeq = response.lastSeq;
        const running = response.runStatus === "QUEUED" || response.runStatus === "RUNNING";
        if (first) { first = false; setLive(running && !finished); }
        setRunStatus(response.runStatus);
        if (response.items.length) setReceived((current) => [...current, ...response.items].sort((a, b) => a.seq - b.seq));
        setError("");
        if (running) timer = window.setTimeout(poll, 1000);
      } catch (reason) {
        if (!active) return;
        const failure = reason && typeof reason === "object" ? reason as { statusCode?: number; status?: number; message?: string } : {};
        const terminal = [401, 403, 404].includes(failure.statusCode ?? failure.status ?? 0);
        setStopped(terminal);
        setError(failure.message ?? (reason instanceof Error ? reason.message : "진행 기록을 가져오지 못했습니다."));
        if (!terminal) timer = window.setTimeout(poll, 5000);
      }
    };
    void poll();
    return () => { active = false; window.clearTimeout(timer); };
    // finished는 처음 열 때 재생 여부만 정하므로 다시 조회할 이유가 아니다
  }, [reviewFlow, runId]);
  useEffect(() => {
    if (shown >= received.length) return;
    // 그래프와 상관없는 기록은 바로, 그래프 칸을 바꾸는 기록은 하나씩 간격을 두고
    let next = shown;
    while (next < received.length && !isGraphStep(received[next])) next += 1;
    const timer = !live ? window.setTimeout(() => setShown(received.length), 0)
      : next > shown ? window.setTimeout(() => setShown(next), 0)
      : window.setTimeout(() => setShown(shown + 1), REPLAY_STEP_MS);
    return () => window.clearTimeout(timer);
  }, [live, received, shown]);
  const events = useMemo(() => received.slice(0, shown), [received, shown]);
  const caughtUp = shown >= received.length;
  const errorBox = error ? <p className="trace-error" role="alert">{stopped ? "진행 기록 조회가 중단되었습니다." : "진행 기록을 다시 연결하는 중입니다."} {error}</p> : null;
  const done = (finished || runStatus === "SUCCEEDED" || runStatus === "FAILED") && caughtUp;
  // 받은 기록을 다 그린 뒤에 실패로 표시한다 (재생 도중에 엉뚱한 단계에 ✕가 붙지 않게)
  const failed = runStatus === "FAILED" && caughtUp;
  const view = <MarketingTrace events={events} adCopy={adCopy} done={done} failed={failed} blockedCode={failed && isGuardrailCode(errorCode) ? errorCode! : null} legal={mode === "legal"} onOpenLaw={onOpenLaw} />;
  if (mode === "marketing") return <div className="trace">{errorBox}{view}</div>;
  // 법무: 마케팅팀이 심의 중에 본 화면을 그대로 다시 보여 준다
  return <div className="trace trace--legal">{errorBox}{view}</div>;
}

/** 마케팅 실시간 경로: 상태 줄 → 지식 그래프 → 추론 과정 (시안 Main) */
/** 가드레일로 멈춘 경우 "입력 내용 확인" 단계에 붙이는 짧은 설명 (사용자를 단정하지 않는 말투) */
const blockedDetail = (code: string) => code === "GUARDRAIL_ERROR" ? "입력 내용을 확인하지 못해 심의를 멈췄습니다"
  : code === "GUARDRAIL_UNSUPPORTED_LANGUAGE" ? "지원하지 않는 언어라서 심의를 시작하지 않았습니다"
  : code === "GUARDRAIL_PII_SOLICITATION" ? "민감한 정보를 요구하는 표현이 있어 심의를 시작하지 않았습니다"
  : code === "GUARDRAIL_PROMPT_INJECTION" ? "광고 문구가 아닌 AI 지시 문장이 있어 심의를 시작하지 않았습니다"
  : "입력 내용 때문에 심의를 시작하지 않았습니다";

function MarketingTrace({ events, adCopy, done, failed, blockedCode = null, legal = false, onOpenLaw }: { events: RunEvent[]; adCopy: string; done: boolean; failed: boolean; /** 가드레일(GUARDRAIL_*) 코드. 있으면 판정 전 입력 확인에서 멈춘 것 */ blockedCode?: string | null; /** 법무 용어로 표시 */ legal?: boolean; onOpenLaw?: (chunkId: string) => void }) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (done) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [done]);
  const latest = events.reduce((max, event) => Math.max(max, stepIndex(event)), -1);
  const judged = events.find((event) => event.step === "JUDGED");
  const finished = done || Boolean(judged);
  const first = events.length ? toTime(events[0].occurredAt) : null;
  const last = events.length ? toTime(events[events.length - 1].occurredAt) : null;
  const elapsed = first === null ? null : Math.max(0, Math.round(((finished ? last ?? first : now) - first) / 1000));
  const graph = useMemo(() => buildTraceGraph(events, !finished, legal ? legalRelationText : undefined), [events, finished, legal]);
  // 처음 나타난 칸·선에만 등장 효과(뿅·솨악)를 준다. 그래프를 다시 그려도 이미 본 것은 다시 움직이지 않는다.
  const seenNodes = useRef(new Set<string>());
  const seenEdges = useRef(new Set<string>());
  // 그래프가 바뀔 때만 새로 만든다 (경과 시간이 1초마다 바뀌어도 그래프는 그대로)
  const flow = useMemo(() => ({
    nodes: graph.nodes.map((node) => ({ ...node, data: { ...node.data, fresh: !seenNodes.current.has(node.id) } })),
    edges: graph.edges.map((edge) => seenEdges.current.has(edge.id) ? edge : { ...edge, className: `${edge.className ?? ""} trace-flow-edge--new` }),
  }), [graph]);
  useEffect(() => {
    graph.nodes.forEach((node) => seenNodes.current.add(node.id));
    graph.edges.forEach((edge) => seenEdges.current.add(edge.id));
  }, [graph]);
  const graphHeight = Math.min(460, Math.max(200, graph.rows * ROW_GAP + 40));
  const has = (state: TraceNodeData["state"]) => graph.nodes.some((node) => node.data.state === state);
  const toggle = (key: string) => setOpen((current) => ({ ...current, [key]: !current[key] }));
  const byStep = (code: string) => events.filter((event) => event.step === code);
  const queries = byStep("QUERY_EXPANDED").flatMap((event) => rows(asObject(event.data).queries));
  const expanded = queries.filter((item) => item.rule !== "original");
  const found = byStep("CANDIDATES_FOUND");
  const lawCandidates = found.filter((event) => asObject(event.data).target !== "CASE").flatMap((event) => rows(asObject(event.data).candidates));
  const caseCandidates = found.filter((event) => asObject(event.data).target === "CASE").flatMap((event) => rows(asObject(event.data).candidates));
  const selected = byStep("EVIDENCE_SELECTED").flatMap((event) => rows(asObject(event.data).selected));
  const titles = useMemo(() => titleIndex(events), [events]);
  // 최종 근거인데 상위 후보 목록에 없던 조항도 후보 목록에 함께 보여 준다 (갑자기 나타난 것처럼 보이지 않게)
  const outside = outsideSelections(events);
  const outsideFound = outside.filter((row) => !row.linked), outsideLinked = outside.filter((row) => row.linked);
  const plus = (kind: "LAW" | "CASE") => { const n = outside.filter((row) => row.kind === kind).length; return n ? ` + 최종 근거 ${n}건` : ""; };
  const outsideNames = (list: Outside[]) => list.map((row) => { const name = nodeName(row.item, titles, true); return legal ? name : withoutPageNo(name); });
  const traceLines = traceItems(events, legal, titles);
  const summary: Record<StepCode, string> = {
    ACCEPTED: byStep("ACCEPTED").length ? "접수 완료" : "",
    QUERY_EXPANDED: queries.length ? (expanded.length ? `확장 검색어 ${expanded.length}개` : "확장 없음, 광고 문구 그대로 검색") : "",
    CANDIDATES_FOUND: found.length ? [lawCandidates.length ? `법령 ${lawCandidates.length}건${plus("LAW")}` : "", caseCandidates.length ? `사례 ${caseCandidates.length}건${plus("CASE")}` : ""].filter(Boolean).join(", ") || "후보 없음" : "",
    LEGAL_TRACE: "",
    EVIDENCE_SELECTED: selected.length ? [`법령 ${selected.filter((item) => item.kind !== "CASE").length}건`, selected.some((item) => item.kind === "CASE") ? `사례 ${selected.filter((item) => item.kind === "CASE").length}건` : ""].filter(Boolean).join(", ") : "",
    JUDGING: judged ? judgedText(judged) : byStep("JUDGING").length ? "판정 모델이 근거를 읽는 중" : "",
  };
  const panels: Partial<Record<StepCode, ReactNode>> = {
    QUERY_EXPANDED: expanded.length ? <ul className="trace-panel">{queries.map((item, index) => <li key={index}><b>{item.rule === "original" ? "광고 문구" : "확장 검색어"}</b>{String(item.text ?? "")}</li>)}</ul> : null,
    CANDIDATES_FOUND: found.length ? <div className="trace-panel">
      {/* 12/31: 건수만 보고 "AI가 본 조항"으로 오해하지 않게 (PDF report_trace.py CANDIDATES_NOTE와 같은 뜻) */}
      <p className="trace-panel__muted">{legal ? "검색으로 찾은 후보의 문서별 건수입니다. AI가 실제로 검토한 조문은 아래 조문 검토에 있습니다." : "검색으로 찾은 후보의 문서별 건수입니다. AI가 실제로 살펴본 조항은 아래 법령 탐색에 있습니다."}</p>
      {lawCandidates.length ? <PanelGroup title={`법령 ${lawCandidates.length}건`} names={candidateNames(lawCandidates, titles)} /> : null}
      {caseCandidates.length ? <PanelGroup title={`사례 ${caseCandidates.length}건`} names={candidateNames(caseCandidates, titles)} /> : null}
      {outsideFound.length ? <PanelGroup title={`상위 목록 밖 최종 근거 ${outsideFound.length}건`} note={legal ? "관련도 순위는 낮았으나 요건을 충족해 채택" : "점수 순위는 목록 밖이었지만 조건을 통과해 최종 근거가 됨"} names={outsideNames(outsideFound)} /> : null}
      {outsideLinked.length ? <PanelGroup title={`연결 조항 ${outsideLinked.length}건`} note={legal ? "채택 조문과 연결되어 함께 채택" : "뽑힌 조항과 이어진 조항이라 함께 넣음"} names={outsideNames(outsideLinked)} /> : null}
      {lawCandidates.length ? <p className="trace-panel__muted trace-panel__foot">법령 점수 상위: {topCandidates(lawCandidates, titles, legal).map((name) => LAW_SHORT.reduce((out, [pattern, word]) => out.replace(pattern, word), name)).join(", ")}</p> : null}
    </div> : null,
    // 마케팅: 같은 문서의 쪽, 사례 번호는 한 줄로 묶어 "N곳" (12/29)
    EVIDENCE_SELECTED: selected.length ? <ul className="trace-panel">{selectedRows(selected, titles, legal)
      .map((item, index) => <li key={index}><b>{item.kind === "CASE" ? "사례" : "법령"}</b>{item.name}</li>)}</ul> : null,
  };
  const table = legal ? reviewTable(events, titles) : [];
  const phase = latest < 0 ? "접수 대기" : phaseOf(latest);
  // 실패하면 실제로 기록이 남은 단계까지만 ✓, 멈춘 단계는 ✕ (판정을 못 했는데 "AI 판정"에 ✓가 붙지 않게).
  // 가드레일 차단은 진행 기록 없이 끝나므로 아래 단계는 모두 대기로 두고 "입력 내용 확인"에 ✕를 단다.
  const judgedOk = Boolean(judged) && judged!.status !== "FAILED" && judged!.status !== "SKIPPED";
  const failedAt = !failed || blockedCode || judgedOk ? -1 : byStep("JUDGING").length || judged ? steps.length - 1 : Math.min(latest + 1, steps.length - 1);
  return <>
    <p className="trace-state">
      <span>AI 심의 상태:</span>
      {failed ? <b className="trace-state__bad">실패</b> : finished ? <b className="trace-state__done">완료</b> : <b>진행 중 ({phase})</b>}
      {elapsed !== null ? <span>경과 {elapsed}초</span> : null}
    </p>
    <p className="trace-copy">광고 문구: “{adCopy}”</p>
    <section className="trace-graph" aria-labelledby="trace-graph-title">
      <div className="trace-heading"><h3 id="trace-graph-title">{legal ? "조문 탐색 경로" : "지식 그래프 탐색 경로"}</h3><span>법령 → 조·별표 → 호 → 목 → 위반 유형</span></div>
      {graph.nodes.length ? <div className="trace-flow" style={{ height: graphHeight }}>
        <TraceFlowCanvas nodes={flow.nodes} edges={flow.edges} height={graphHeight} running={!finished} />
      </div> : <p className="trace-empty">{blockedCode ? "입력 내용 확인에서 멈춰 조문을 찾지 않았습니다." : finished ? "이번 검토에서는 조문 단위로 거쳐 간 경로가 없습니다." : "조문을 찾는 중입니다."}</p>}
      <ul className="sr-only" aria-label="지식 그래프 연결">{graph.edges.filter((edge) => edge.source !== "ad-copy").map((edge) => <li key={edge.id}>{graph.nodes.find((node) => node.id === edge.source)?.data.label} → {graph.nodes.find((node) => node.id === edge.target)?.data.label}</li>)}</ul>
      {graph.nodes.length ? <div className="trace-legend">
        {/* 그래프에 실제로 있는 칸만 범례에 (지금 보는 곳은 심의 중에만) */}
        {!finished ? <span><i className="trace-swatch trace-swatch--active" />지금 보는 곳</span> : null}
        {has("selected") ? <span><i className="trace-swatch trace-swatch--selected" />{legal ? "채택한 근거" : "선택한 근거 경로"}</span> : null}
        {has("dropped") ? <span><i className="trace-swatch trace-swatch--dropped" />{legal ? "배제한 후보" : "제외한 후보"}</span> : null}
        {has("violation") ? <span><i className="trace-swatch trace-swatch--violation" />위반 유형</span> : null}
        {has("suitable") ? <span><i className="trace-swatch trace-swatch--suitable" />판정 결과</span> : null}
      </div> : null}
    </section>
    {legal ? <section className="trace-table" aria-labelledby="trace-table-title">
      <h3 id="trace-table-title">근거 검토표</h3>
      {table.length ? <table><thead><tr><th scope="col">채택한 근거</th><th scope="col">구분</th></tr></thead><tbody>{table.map((row, index) => <tr key={index}><td>{onOpenLaw && !row.isCase ? <button type="button" className="trace-table__law" title="법령 원문 보기" onClick={() => onOpenLaw(row.id)}>{row.label}<Icon name="book" size={14} /></button> : row.label}</td><td><span className="trace-badges">{row.cited ? <span className="trace-verdict trace-verdict--adopted">판정 인용</span> : null}{row.linked
        ? <span className="trace-verdict trace-verdict--linked"><Icon name="link" size={12} strokeWidth={2} />연결 조문</span>
        : <span className="trace-verdict trace-verdict--direct"><Icon name="search" size={12} strokeWidth={2} />직접 검색</span>}</span></td></tr>)}</tbody></table> : <p className="trace-empty">채택한 근거가 없습니다.</p>}
      {table.length ? <dl className="trace-glossary" aria-label="용어 풀이">{/* 용어 풀이 (12/24): 표의 배지 모양 그대로 + 뜻 */}
        <div><dt><span className="trace-verdict trace-verdict--adopted">판정 인용</span></dt><dd>AI가 판정에 인용한 근거</dd></div>
        <div><dt><span className="trace-verdict trace-verdict--direct"><Icon name="search" size={12} strokeWidth={2} />직접 검색</span></dt><dd>광고 문구로 찾은 근거</dd></div>
        <div><dt><span className="trace-verdict trace-verdict--linked"><Icon name="link" size={12} strokeWidth={2} />연결 조문</span></dt><dd>채택 조문에서 이어 확인한 조문</dd></div>
      </dl> : null}
    </section> : null}
    <section className="trace-process" aria-labelledby="trace-process-title">
      <h3 id="trace-process-title">{legal ? "검토 과정" : "추론 과정"}</h3>
      <ol>{blockedCode ? <li className="is-failed">
        <span className="trace-mark" aria-hidden="true"><span className="trace-mark__failed">✕</span></span>
        <div><div className="trace-step__head">
          <strong>{legal ? "입력 내용 검토" : "입력 내용 확인"}</strong>
          <span className="sr-only">멈춤</span>
          <span className="trace-step__detail">{blockedDetail(blockedCode)}</span>
        </div></div>
      </li> : null}{steps.map(([code, marketingTitle], index) => {
        const title = legal ? legalStepTitle[code] : marketingTitle;
        const isFailed = index === failedAt;
        const isDone = failed ? index <= latest && !isFailed : finished ? latest >= index || code === "JUDGING" : index < latest;
        const isActive = !finished && !failed && index === latest;
        const panel = panels[code];
        const expanded = Boolean(open[code]);
        return <li key={code} className={isFailed ? "is-failed" : isDone || isActive ? "" : "is-pending"}>
          <span className="trace-mark" aria-hidden="true">{isFailed ? <span className="trace-mark__failed">✕</span> : isDone ? <span className="trace-mark__done">✓</span> : isActive ? <span className="trace-mark__active" /> : <span className="trace-mark__pending" />}</span>
          <div>
            <div className="trace-step__head">
              <strong>{title}</strong>
              <span className="sr-only">{isFailed ? "멈춤" : isDone ? "완료" : isActive ? "진행 중" : "대기"}</span>
              {summary[code] || isFailed ? <span className="trace-step__detail">{summary[code] || "이 단계에서 멈췄습니다"}</span> : null}
              {panel && isDone ? <button type="button" className="trace-toggle" aria-expanded={expanded} onClick={() => toggle(code)}>{expanded ? "접기" : "자세히 보기"}</button> : null}
            </div>
            {panel && isDone && expanded ? panel : null}
            {code === "LEGAL_TRACE" && traceLines.length ? <ul className="trace-lines">{traceLines.map((line, lineIndex) => {
              const lineOpen = Boolean(open[line.key]);
              return <li key={line.key} className={!finished && lineIndex === traceLines.length - 1 ? "is-current" : ""}>
                {withDocNames(line.text)}
                {line.badge ? <span className="trace-lines__badge">{line.badge}</span> : null}
                {line.note ? <span className="trace-lines__why">{line.note}</span> : null}
                {line.names ? <button type="button" className="trace-toggle trace-toggle--inline" aria-expanded={lineOpen} onClick={() => setOpen((current) => ({ ...current, [line.key]: !lineOpen }))}>{lineOpen ? "접기" : "펼치기"}</button> : null}
                {line.names && lineOpen ? <ol className="trace-sublist trace-sublist--numbered">{line.sections ? line.sections.flatMap((section) => [<li key={section.title} className="trace-sublist__head">{section.title}</li>, ...section.names.map((name, nameIndex) => <li key={`${section.title}:${nameIndex}`}>{withDocNames(name)}</li>)])
                  : line.names.map((name, nameIndex) => <li key={nameIndex}>{withDocNames(name)}</li>)}</ol> : null}
              </li>;
            })}</ul> : null}
            {code === "LEGAL_TRACE" && traceLines.some((line) => [line.text, ...(line.names ?? [])].some((text) => text.includes("식품표시광고법"))) ? <p className="trace-lines__note">{LAW_SHORT_NOTE}</p> : null}
          </div>
        </li>;
      })}</ol>
    </section>
  </>;
}

/** 그래프 상자: 굵은 이름 + 작은 소속 */
function TraceNodeView({ data }: NodeProps<Node<TraceNodeData>>) {
  return <div className={`trace-flow-node trace-flow-node--${data.state}${data.fresh ? " trace-flow-node--fresh" : ""}`}>
    <Handle type="target" position={Position.Left} isConnectable={false} />
    <b>{data.label}</b>{data.sub ? <small>{data.sub}</small> : null}
    <Handle type="source" position={Position.Right} isConnectable={false} />
  </div>;
}
const nodeTypes = { trace: TraceNodeView };

// 화면이 좁으면 작게 줄여서라도 그래프 전체(왼쪽 끝 조문~위반 유형)를 보여 준다
const FIT_VIEW = { padding: 0.12, minZoom: 0.2, maxZoom: 1 };
const NODE_WIDTH = 168;
const NODE_HEIGHT = 56;
/** 법 조문 → 별표 1 → 호 → 목 → 판정 */
const COLUMNS = 5;
type FlowNodes = ReturnType<typeof buildTraceGraph>["nodes"];
function TraceFlowCanvas({ nodes, edges, height, running }: { nodes: FlowNodes; edges: ReturnType<typeof buildTraceGraph>["edges"]; height: number; running: boolean }) {
  const [flow, setFlow] = useState<ReactFlowInstance<Node<TraceNodeData>> | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const placedWidth = useRef(0);
  // 창 크기가 바뀌면 다시 맞춘다
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!box.current) return;
    const element = box.current;
    const measure = () => setWidth(element.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  // 잰 칸 크기를 보관했다가 다시 넘긴다. 안 넘기면 그래프가 바뀔 때마다 React Flow가 크기를 잊어 칸이 숨고 선이 사라진다
  const [sizes, setSizes] = useState<Record<string, { width: number; height: number }>>({});
  const onNodesChange = useCallback<OnNodesChange<Node<TraceNodeData>>>((changes) => {
    const measured = changes.applyTo(nodes).flatMap((node) => node.measured?.width && node.measured.height ? [[node.id, { width: node.measured.width, height: node.measured.height }] as const] : []);
    if (measured.length) setSizes((current) => ({ ...current, ...Object.fromEntries(measured) }));
  }, [nodes]);
  const sized = useMemo(() => nodes.map((node) => sizes[node.id] ? { ...node, measured: sizes[node.id] } : node), [nodes, sizes]);
  // 심의 중에는 판정 칸 자리까지 미리 비워 두어, 판정이 나와도 화면이 옆으로 밀리지 않게 한다
  const right = Math.max(...nodes.map((node) => node.position.x), running ? (COLUMNS - 1) * COLUMN_GAP : 0) + NODE_WIDTH;
  const bottom = Math.max(...nodes.map((node) => node.position.y)) + NODE_HEIGHT;
  const left = running ? 0 : Math.min(...nodes.map((node) => node.position.x));
  useEffect(() => {
    if (!flow || !width) return;
    const view = getViewportForBounds({ x: left, y: 0, width: right - left, height: bottom }, width, height, FIT_VIEW.minZoom, FIT_VIEW.maxZoom, FIT_VIEW.padding);
    void flow.setViewport(view, { duration: placedWidth.current === width ? 400 : 0 });
    placedWidth.current = width;
  }, [flow, left, right, bottom, height, width]);
  return <div ref={box} style={{ height: "100%" }}><ReactFlow proOptions={{ hideAttribution: true }} onInit={setFlow} nodes={sized} edges={edges} onNodesChange={onNodesChange} nodeTypes={nodeTypes} fitViewOptions={FIT_VIEW} minZoom={FIT_VIEW.minZoom} maxZoom={1.5} nodesDraggable={false} nodesConnectable={false} elementsSelectable={false} zoomOnScroll={false} preventScrolling={false} aria-label="지식 그래프 탐색 경로"><Background color="#dce3ee" gap={20} /><Controls showInteractive={false} fitViewOptions={FIT_VIEW} /></ReactFlow></div>;
}
