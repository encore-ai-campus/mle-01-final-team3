import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ReactFlow, Background, Controls, Handle, Position, type NodeProps, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { buildTraceGraph, ROW_GAP, type TraceNodeData } from "./traceGraph";
import type { ReviewFlowApi } from "../../api/reviewFlowApi";
import { asObject, finalCandidates, nodeLabel, reasonLabel, rows, type RunEvent } from "../../api/runEvents";
import type { EvidenceHierarchy } from "../../api/reviewFlowTypes";

type StepCode = "ACCEPTED" | "QUERY_EXPANDED" | "CANDIDATES_FOUND" | "LEGAL_TRACE" | "EVIDENCE_SELECTED" | "JUDGING";
const steps: [StepCode, string][] = [
  ["ACCEPTED", "심의 작업 접수"], ["QUERY_EXPANDED", "검색어 확장"],
  ["CANDIDATES_FOUND", "후보 근거 검색"], ["LEGAL_TRACE", "법령 탐색"],
  ["EVIDENCE_SELECTED", "근거 확정"], ["JUDGING", "AI 판정"],
];
const stepIndex = (event: RunEvent) => steps.findIndex(([code]) => code === event.step || (code === "JUDGING" && event.step === "JUDGED"));
const relationText: Record<string, string> = { DEFINED_BY: "연결 조항", REFERENCES: "인용 조항", PART_OF: "상위 조항" };
const withTitle = (value: unknown) => { const node = asObject(value); const label = nodeLabel(node); return typeof node.title === "string" && node.title && node.title !== label ? `「${node.title}」 ${label}` : label; };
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
/** 법령 탐색 한 줄 (쉬운 말) */
const traceLine = (event: RunEvent): string => {
  const data = asObject(event.data);
  if (event.kind === "LOOKING") return `${withTitle(data.node)}에서 찾는 중`;
  if (event.kind === "HOP") return `${nodeLabel(data.from)}에서 ${relationText[String(data.relation)] ?? "연결된 조항"} ${euroRo(nodeLabel(data.to))} 이동`;
  if (event.kind === "EXAMINING") return `${nodeLabel(data.node)} 검토 중`;
  if (event.kind === "DROPPED") return `${eunNeun(nodeLabel(data.node))} 제외 · ${reasonLabel[String(data.reason)] ?? "기타 사유"}${typeof data.detail === "string" && data.detail ? ` (${data.detail})` : ""}`;
  if (event.kind === "SELECTED") return `${eulReul(nodeLabel(data.node))} 근거로 선택`;
  if (event.kind === "FOUND") return `후보 ${rows(data.nodes).length}개 발견`;
  return "";
};
const detail = (event: RunEvent): string => {
  const data = asObject(event.data);
  if (event.step === "LEGAL_TRACE") return traceLine(event);
  if (event.step === "QUERY_EXPANDED") return `검색어 ${rows(data.queries).length}개: ${rows(data.queries).map((item) => String(item.text ?? "")).filter(Boolean).join(" · ")}`;
  if (event.step === "CANDIDATES_FOUND") return `${data.target === "CASE" ? "사례" : "법령"} 후보 ${rows(data.candidates).length}건`;
  if (event.step === "EVIDENCE_SELECTED") return `근거 ${rows(data.selected).length}건 확정`;
  if (event.step === "JUDGED") return judgedText(event);
  return "";
};
const judgedText = (event: RunEvent): string => {
  const data = asObject(event.data);
  if (event.status === "FAILED" || event.status === "SKIPPED") return "AI 판정 실패";
  if (data.decision === "UNSUITABLE") return `부적합 의심${typeof data.violationCode === "string" && data.violationCode ? ` · 위반 유형 ${data.violationCode}` : ""}`;
  return data.decision === "SUITABLE" ? "적합" : "판정 완료";
};
const phaseOf = (index: number) => index < 3 ? "근거 검색" : index === 3 ? "법령 탐색" : "AI 판정";
const toTime = (value: string) => { const time = Date.parse(value); return Number.isNaN(time) ? null : time; };

export function InferenceTrace({ reviewFlow, runId, mode, adCopy = "광고 문구", hierarchies = [], finished = false }: { reviewFlow: ReviewFlowApi; runId: string; mode: "marketing" | "legal"; adCopy?: string; hierarchies?: EvidenceHierarchy[]; /** 화면이 실행 종료(성공·실패)를 이미 알면 true */ finished?: boolean }) {
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [runStatus, setRunStatus] = useState<string>("");
  const [error, setError] = useState("");
  const [stopped, setStopped] = useState(false);
  const [tab, setTab] = useState(0);
  useEffect(() => {
    let active = true, afterSeq = 0, attempt = 0;
    let timer: number | undefined;
    setEvents([]); setError(""); setStopped(false); setRunStatus("");
    const poll = async () => {
      try {
        const response = await reviewFlow.getRunEvents(runId, afterSeq);
        if (!active) return;
        afterSeq = response.lastSeq;
        setRunStatus(response.runStatus);
        setEvents((current) => [...current, ...response.items].sort((a, b) => a.seq - b.seq));
        setError("");
        if (response.runStatus === "QUEUED" || response.runStatus === "RUNNING") timer = window.setTimeout(poll, [2000, 4000, 5000][Math.min(attempt++, 2)]);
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
  }, [reviewFlow, runId]);
  const errorBox = error ? <p className="trace-error" role="alert">{stopped ? "진행 기록 조회가 중단되었습니다." : "진행 기록을 다시 연결하는 중입니다."} {error}</p> : null;
  if (mode === "marketing") return <div className="trace">{errorBox}<MarketingTrace events={events} adCopy={adCopy} hierarchies={hierarchies} done={finished || runStatus === "SUCCEEDED" || runStatus === "FAILED"} failed={runStatus === "FAILED"} /></div>;
  const candidates = finalCandidates(events);
  const queries = events.filter((event) => event.step === "QUERY_EXPANDED").flatMap((event) => rows(asObject(event.data).queries));
  const hops = events.filter((event) => event.kind === "HOP");
  const cards = [
    { name: `선택한 근거 ${candidates.filter((item) => item.kind === "SELECTED").length}`, items: candidates.filter((item) => item.kind === "SELECTED").map((item) => `${item.label} · ${item.reason}`) },
    { name: `제외한 후보 ${candidates.filter((item) => item.kind === "DROPPED").length}`, items: candidates.filter((item) => item.kind === "DROPPED").map((item) => `${item.label} · ${item.reason}`) },
    { name: `검색어 ${queries.length}`, items: queries.map((item) => `${item.rule === "original" ? "원문" : "확장"} · ${item.text}`) },
    { name: "탐색 경로", items: hops.map((event) => `${nodeLabel(asObject(event.data).from)} → ${nodeLabel(asObject(event.data).to)}`) },
  ];
  return <div className="trace">
    {errorBox}
    <div className="trace-legal"><h3>AI는 이렇게 판단했어요</h3><div className="trace-summary"><div><b>1 · 찾기</b><strong>후보 {events.filter((event) => event.step === "CANDIDATES_FOUND").reduce((sum, event) => sum + rows(asObject(event.data).candidates).length, 0)}건</strong></div><div><b>2 · 거르기</b><strong>{candidates.filter((item) => item.kind === "SELECTED").length}건 선택 · {candidates.filter((item) => item.kind === "DROPPED").length}건 제외</strong></div><div><b>3 · 판단</b><strong>{events.find((event) => event.step === "JUDGED") ? detail(events.find((event) => event.step === "JUDGED")!) : "기록 없음"}</strong></div></div>
      <div className="trace-tabs" role="tablist" aria-label="AI 판단 기록">{cards.map((card, index) => <button type="button" role="tab" aria-selected={tab === index} key={card.name} onClick={() => setTab(index)}>{card.name}</button>)}</div>
      <div role="tabpanel"><h4>{cards[tab].name}</h4>{cards[tab].items.length ? <ul>{cards[tab].items.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul> : <p>기록된 항목이 없습니다.</p>}</div></div>
  </div>;
}

/** 마케팅 실시간 경로: 상태 줄 → 지식 그래프 → 추론 과정 (시안 Main) */
function MarketingTrace({ events, adCopy, hierarchies, done, failed }: { events: RunEvent[]; adCopy: string; hierarchies: EvidenceHierarchy[]; done: boolean; failed: boolean }) {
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
  const graph = useMemo(() => buildTraceGraph(events, adCopy, hierarchies, !finished), [events, adCopy, hierarchies, finished]);
  const toggle = (key: string) => setOpen((current) => ({ ...current, [key]: !current[key] }));
  const byStep = (code: string) => events.filter((event) => event.step === code);
  const queries = byStep("QUERY_EXPANDED").flatMap((event) => rows(asObject(event.data).queries));
  const found = byStep("CANDIDATES_FOUND");
  const lawCandidates = found.filter((event) => asObject(event.data).target !== "CASE").flatMap((event) => rows(asObject(event.data).candidates));
  const caseCandidates = found.filter((event) => asObject(event.data).target === "CASE").flatMap((event) => rows(asObject(event.data).candidates));
  const selected = byStep("EVIDENCE_SELECTED").flatMap((event) => rows(asObject(event.data).selected));
  const traceLines = byStep("LEGAL_TRACE").map((event) => ({ seq: event.seq, text: traceLine(event) })).filter((line) => line.text);
  const summary: Record<StepCode, string> = {
    ACCEPTED: byStep("ACCEPTED").length ? "접수 완료" : "",
    QUERY_EXPANDED: queries.length ? `확장 검색어 ${queries.filter((item) => item.rule !== "original").length}개` : "",
    CANDIDATES_FOUND: found.length ? [lawCandidates.length ? `법령 ${lawCandidates.length}건` : "", caseCandidates.length ? `사례 ${caseCandidates.length}건` : ""].filter(Boolean).join(" · ") || "후보 없음" : "",
    LEGAL_TRACE: "",
    EVIDENCE_SELECTED: selected.length ? [`법령 ${selected.filter((item) => item.kind !== "CASE").length}건`, selected.some((item) => item.kind === "CASE") ? `사례 ${selected.filter((item) => item.kind === "CASE").length}건` : ""].filter(Boolean).join(" · ") : "",
    JUDGING: judged ? judgedText(judged) : byStep("JUDGING").length ? "판정 모델이 근거를 읽는 중" : "",
  };
  const panels: Partial<Record<StepCode, ReactNode>> = {
    QUERY_EXPANDED: queries.length ? <ul className="trace-panel">{queries.map((item, index) => <li key={index}><b>{item.rule === "original" ? "광고 문구" : "확장 검색어"}</b>{String(item.text ?? "")}</li>)}</ul> : null,
    CANDIDATES_FOUND: found.length ? <div className="trace-panel">
      {lawCandidates.length ? <p><b>법령 {lawCandidates.length}건</b> · {lawCandidates.slice(0, 6).map((item) => nodeLabel(item)).join(" · ")}{lawCandidates.length > 6 ? " 외" : ""}</p> : null}
      {caseCandidates.length ? <p><b>사례 {caseCandidates.length}건</b> · {caseCandidates.slice(0, 4).map((item) => nodeLabel(item)).join(" · ")}{caseCandidates.length > 4 ? " 외" : ""}</p> : null}
    </div> : null,
    EVIDENCE_SELECTED: selected.length ? <ul className="trace-panel">{selected.map((item, index) => <li key={index}><b>{item.kind === "CASE" ? "사례" : "법령"}</b>{withTitle(item)}</li>)}</ul> : null,
  };
  const phase = latest < 0 ? "접수 대기" : phaseOf(latest);
  return <>
    <p className="trace-state">
      <span>AI 심의 상태:</span>
      {failed ? <b className="trace-state__bad">실패</b> : finished ? <b className="trace-state__done">완료</b> : <b>진행 중 · {phase}</b>}
      {elapsed !== null ? <span>경과 {elapsed}초</span> : null}
    </p>
    <p className="trace-copy">광고 문구: “{adCopy}”</p>
    <section className="trace-graph" aria-labelledby="trace-graph-title">
      <div className="trace-heading"><h3 id="trace-graph-title">지식 그래프 탐색 경로</h3><span>법령 → 조·별표 → 호 → 목 → 위반 유형</span></div>
      <div className="trace-flow" style={{ height: Math.min(520, Math.max(220, graph.rows * ROW_GAP + 48)) }}>
        <TraceFlowCanvas nodes={graph.nodes} edges={graph.edges} rows={graph.rows} />
      </div>
      <ul className="sr-only" aria-label="지식 그래프 연결">{graph.edges.filter((edge) => edge.source !== "ad-copy").map((edge) => <li key={edge.id}>{graph.nodes.find((node) => node.id === edge.source)?.data.label} → {graph.nodes.find((node) => node.id === edge.target)?.data.label}</li>)}</ul>
      <div className="trace-legend">
        <span><i className="trace-swatch trace-swatch--active" />지금 보는 곳</span>
        <span><i className="trace-swatch trace-swatch--selected" />선택한 근거 경로</span>
        <span><i className="trace-swatch trace-swatch--dropped" />제외한 후보</span>
        <span><i className="trace-swatch trace-swatch--violation" />위반 유형</span>
      </div>
    </section>
    <section className="trace-process" aria-labelledby="trace-process-title">
      <h3 id="trace-process-title">추론 과정</h3>
      <ol>{steps.map(([code, title], index) => {
        const isDone = finished ? latest >= index || code === "JUDGING" : index < latest;
        const isActive = !finished && index === latest;
        const panel = panels[code];
        const expanded = Boolean(open[code]);
        return <li key={code} className={isDone || isActive ? "" : "is-pending"}>
          <span className="trace-mark" aria-hidden="true">{isDone ? <span className="trace-mark__done">✓</span> : isActive ? <span className="trace-mark__active" /> : <span className="trace-mark__pending" />}</span>
          <div>
            <div className="trace-step__head">
              <strong>{title}</strong>
              <span className="sr-only">{isDone ? "완료" : isActive ? "진행 중" : "대기"}</span>
              {summary[code] ? <span className="trace-step__detail">{summary[code]}</span> : null}
              {panel && isDone ? <button type="button" className="trace-toggle" aria-expanded={expanded} onClick={() => toggle(code)}>{expanded ? "접기" : "자세히 보기"}</button> : null}
            </div>
            {panel && isDone && expanded ? panel : null}
            {code === "LEGAL_TRACE" && traceLines.length ? <ul className="trace-lines">{traceLines.map((line, lineIndex) => <li key={line.seq} className={!finished && lineIndex === traceLines.length - 1 ? "is-current" : ""}>{line.text}</li>)}</ul> : null}
          </div>
        </li>;
      })}</ol>
    </section>
  </>;
}

/** 그래프 상자: 굵은 이름 + 작은 소속 */
function TraceNodeView({ data }: NodeProps<Node<TraceNodeData>>) {
  return <div className={`trace-flow-node trace-flow-node--${data.state}`}>
    <Handle type="target" position={Position.Left} isConnectable={false} />
    <b>{data.label}</b>{data.sub ? <small>{data.sub}</small> : null}
    <Handle type="source" position={Position.Right} isConnectable={false} />
  </div>;
}
const nodeTypes = { trace: TraceNodeView };

function TraceFlowCanvas({ nodes, edges, rows }: { nodes: ReturnType<typeof buildTraceGraph>["nodes"]; edges: ReturnType<typeof buildTraceGraph>["edges"]; rows: number }) {
  // 노드 수·높이가 바뀌면 다시 그려서 처음 화면 맞춤(fitView)이 매번 적용되게 함
  return <ReactFlow key={`${nodes.length}:${edges.length}:${rows}`} nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.12, minZoom: 0.8, maxZoom: 1 }} minZoom={0.5} maxZoom={1.5} nodesDraggable={false} nodesConnectable={false} elementsSelectable={false} zoomOnScroll={false} panOnScroll preventScrolling={false} aria-label="지식 그래프 탐색 경로"><Background color="#dce3ee" gap={20} /><Controls showInteractive={false} /></ReactFlow>;
}
