import { useEffect, useState } from "react";
import { ReactFlow, Background, Controls, ReactFlowProvider, useReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { buildTraceGraph } from "./traceGraph";
import type { ReviewFlowApi } from "../../api/reviewFlowApi";
import { asObject, finalCandidates, nodeLabel, reasonLabel, rows, type RunEvent } from "../../api/runEvents";
import type { EvidenceHierarchy } from "../../api/reviewFlowTypes";

const steps = [
  ["ACCEPTED", "심의 작업 접수"], ["QUERY_EXPANDED", "검색어 확장"],
  ["CANDIDATES_FOUND", "후보 근거 검색"], ["LEGAL_TRACE", "법령 탐색"],
  ["EVIDENCE_SELECTED", "근거 확정"], ["JUDGING", "AI 판정"],
] as const;
const detail = (event: RunEvent): string => {
  const data = asObject(event.data);
  if (event.step === "QUERY_EXPANDED") return `검색어 ${rows(data.queries).length}개: ${rows(data.queries).map((item) => String(item.text ?? "")).filter(Boolean).join(" · ")}`;
  if (event.step === "CANDIDATES_FOUND") return `${data.target === "CASE" ? "사례" : "법령"} 후보 ${rows(data.candidates).length}건`;
  if (event.kind === "HOP") return `${nodeLabel(data.from)} → ${nodeLabel(data.to)}`;
  if (event.kind === "LOOKING") return `${nodeLabel(data.node)}에서 찾는 중`;
  if (event.kind === "EXAMINING") return `${nodeLabel(data.node)} 검토 중`;
  if (event.kind === "DROPPED" || event.kind === "SELECTED") return `${nodeLabel(data.node)} ${event.kind === "DROPPED" ? "제외" : "선택"} · ${reasonLabel[String(data.reason)] ?? "사유 기록 없음"}`;
  if (event.step === "EVIDENCE_SELECTED") return `근거 ${rows(data.selected).length}건 확정`;
  if (event.step === "JUDGED") return event.status === "FAILED" ? "AI 판정 실패" : `${data.decision === "SUITABLE" ? "적합" : data.decision === "UNSUITABLE" ? "부적합" : "판정"} 완료`;
  return "";
};

export function InferenceTrace({ reviewFlow, runId, mode, adCopy = "광고 문구", hierarchies = [] }: { reviewFlow: ReviewFlowApi; runId: string; mode: "marketing" | "legal"; adCopy?: string; hierarchies?: EvidenceHierarchy[] }) {
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [error, setError] = useState("");
  const [stopped, setStopped] = useState(false);
  const [tab, setTab] = useState(0);
  useEffect(() => {
    let active = true, afterSeq = 0, attempt = 0;
    let timer: number | undefined;
    setEvents([]); setError(""); setStopped(false);
    const poll = async () => {
      try {
        const response = await reviewFlow.getRunEvents(runId, afterSeq);
        if (!active) return;
        afterSeq = response.lastSeq;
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
  const candidates = finalCandidates(events);
  const graph = buildTraceGraph(events, adCopy, hierarchies);
  const queries = events.filter((event) => event.step === "QUERY_EXPANDED").flatMap((event) => rows(asObject(event.data).queries));
  const hops = events.filter((event) => event.kind === "HOP");
  const cards = [
    { name: `선택한 근거 ${candidates.filter((item) => item.kind === "SELECTED").length}`, items: candidates.filter((item) => item.kind === "SELECTED").map((item) => `${item.label} · ${item.reason}`) },
    { name: `제외한 후보 ${candidates.filter((item) => item.kind === "DROPPED").length}`, items: candidates.filter((item) => item.kind === "DROPPED").map((item) => `${item.label} · ${item.reason}`) },
    { name: `검색어 ${queries.length}`, items: queries.map((item) => `${item.rule === "original" ? "원문" : "확장"} · ${item.text}`) },
    { name: "탐색 경로", items: hops.map((event) => detail(event)) },
  ];
  return <div className="trace">
    {error ? <p role="alert">{stopped ? "진행 기록 조회가 중단되었습니다." : "진행 기록을 다시 연결하는 중입니다."} {error}</p> : null}
    {mode === "marketing" ? <>
      <div className="trace-graph"><div className="trace-heading"><h3>지식 그래프 탐색 경로</h3><span>기록된 연결만 표시</span></div>
        <div className="trace-flow" aria-label="광고 문구에서 검색 후보와 법령 연결까지의 그래프">
          <ReactFlowProvider><TraceFlowCanvas nodes={graph.nodes} edges={graph.edges} /></ReactFlowProvider>
        </div>
        {hops.length ? <ul className="sr-only" aria-label="법령 연결 목록">{hops.map((event) => <li key={event.seq}>{detail(event)}</li>)}</ul> : null}
        <div className="trace-legend"><span>◯ 지금 보는 곳</span><span>■ 선택한 근거 경로</span><span>▧ 제외한 후보</span></div>
      </div>
      <div className="trace-process"><h3>추론 과정</h3><ol>{steps.map(([code, title]) => {
        const matching = events.filter((event) => event.step === code || (code === "JUDGING" && event.step === "JUDGED"));
        return <li key={code}><span className={`trace-status ${matching.length ? "trace-status--done" : ""}`}>{matching.length ? "✓" : "○"}</span><div><strong>{title}</strong>{matching.length ? <ul>{matching.map((event) => <li key={event.seq}>{detail(event) || (event.status === "STARTED" ? "진행 중" : "완료")}</li>)}</ul> : <p>대기 중</p>}</div></li>;
      })}</ol></div>
    </> : <div className="trace-legal"><h3>AI는 이렇게 판단했어요</h3><div className="trace-summary"><div><b>1 · 찾기</b><strong>후보 {events.filter((event) => event.step === "CANDIDATES_FOUND").reduce((sum, event) => sum + rows(asObject(event.data).candidates).length, 0)}건</strong></div><div><b>2 · 거르기</b><strong>{candidates.filter((item) => item.kind === "SELECTED").length}건 선택 · {candidates.filter((item) => item.kind === "DROPPED").length}건 제외</strong></div><div><b>3 · 판단</b><strong>{events.find((event) => event.step === "JUDGED") ? detail(events.find((event) => event.step === "JUDGED")!) : "기록 없음"}</strong></div></div>
      <div className="trace-tabs" role="tablist" aria-label="AI 판단 기록">{cards.map((card, index) => <button type="button" role="tab" aria-selected={tab === index} key={card.name} onClick={() => setTab(index)}>{card.name}</button>)}</div>
      <div role="tabpanel"><h4>{cards[tab].name}</h4>{cards[tab].items.length ? <ul>{cards[tab].items.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul> : <p>기록된 항목이 없습니다.</p>}</div></div>}
  </div>;
}

function TraceFlowCanvas({ nodes, edges }: { nodes: ReturnType<typeof buildTraceGraph>["nodes"]; edges: ReturnType<typeof buildTraceGraph>["edges"] }) {
  const { fitView } = useReactFlow();
  useEffect(() => { void fitView({ padding: 0.15, duration: 250 }); }, [fitView, nodes.length, edges.length]);
  return <ReactFlow nodes={nodes} edges={edges} fitView nodesDraggable={false} nodesConnectable={false} elementsSelectable={false} zoomOnScroll={false} panOnScroll aria-label="지식 그래프 탐색 경로"><Background color="#dce3ee" gap={20} /><Controls showInteractive={false} /></ReactFlow>;
}
