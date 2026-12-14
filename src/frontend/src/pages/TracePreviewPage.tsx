import { useMemo, useState } from "react";
import { InferenceTrace } from "../components/domain/InferenceTrace";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import type { RunEvent } from "../api/runEvents";
import type { EvidenceHierarchy } from "../api/reviewFlowTypes";

const occurredAt = "2026-12-11T10:00:00+09:00";
const law = { chunkId: "law:8-1-2", label: "식품표시광고법 제8조 제1항 제2호" };
const related = { chunkId: "rule:1", label: "시행령 별표 1" };
const unrelated = { chunkId: "case:1", label: "참고 사례" };
const sampleEvents: RunEvent[] = [
  { seq: 1, step: "ACCEPTED", status: "DONE", occurredAt },
  { seq: 2, step: "QUERY_EXPANDED", status: "DONE", occurredAt, data: { queries: [{ rule: "original", text: "고혈압 예방" }] } },
  { seq: 3, step: "CANDIDATES_FOUND", status: "DONE", occurredAt, data: { target: "LAW", method: "vector_cypher+bm25_rrf", candidates: [law, unrelated] } },
  { seq: 4, step: "LEGAL_TRACE", kind: "LOOKING", status: "DONE", occurredAt, data: { node: law } },
  { seq: 5, step: "LEGAL_TRACE", kind: "HOP", status: "DONE", occurredAt, data: { from: law, to: related, relation: "REFERENCES" } },
  { seq: 6, step: "LEGAL_TRACE", kind: "DROPPED", status: "DONE", occurredAt, data: { node: unrelated, reason: "LOW_RELEVANCE" } },
  { seq: 7, step: "LEGAL_TRACE", kind: "SELECTED", status: "DONE", occurredAt, data: { node: law, reason: "BEST_MATCH" } },
  { seq: 8, step: "EVIDENCE_SELECTED", status: "DONE", occurredAt, data: { selected: [law] } },
  { seq: 9, step: "JUDGED", status: "DONE", occurredAt, data: { decision: "UNSUITABLE" } },
];

const hierarchy: EvidenceHierarchy = {
  documentId: "food-law", targetChunkId: law.chunkId, complete: true, issues: [],
  nodes: [
    { id: "food-law", nodeType: "DOCUMENT", label: "식품표시광고법", documentId: "food-law", parentId: null, article: null, paragraph: null, item: null, subitem: null, sourcePage: null, sourceSpan: null, documentVersion: null },
    { id: "law:8", nodeType: "ARTICLE", label: "제8조", documentId: "food-law", parentId: "food-law", article: 8, paragraph: null, item: null, subitem: null, sourcePage: null, sourceSpan: null, documentVersion: null },
    { id: "law:8-1", nodeType: "PARAGRAPH", label: "제8조 제1항", documentId: "food-law", parentId: "law:8", article: 8, paragraph: 1, item: null, subitem: null, sourcePage: null, sourceSpan: null, documentVersion: null },
    { id: law.chunkId, nodeType: "ITEM", label: law.label, documentId: "food-law", parentId: "law:8-1", article: 8, paragraph: 1, item: 2, subitem: null, sourcePage: null, sourceSpan: null, documentVersion: null },
  ],
  edges: [
    { type: "PARENT", fromId: law.chunkId, toId: "law:8-1", direction: "OUTGOING", basis: "CHUNK_METADATA" },
    { type: "PARENT", fromId: "law:8-1", toId: "law:8", direction: "OUTGOING", basis: "CHUNK_METADATA" },
    { type: "BELONGS_TO_DOCUMENT", fromId: "law:8", toId: "food-law", direction: "OUTGOING", basis: "CHUNK_METADATA" },
  ],
};

export function TracePreviewPage() {
  const [replay, setReplay] = useState(0);
  const [finished, setFinished] = useState(false);
  const reviewFlow = useMemo(() => ({
    getRunEvents: async (_runId: string, afterSeq = 0) => {
      const items = sampleEvents.filter((event) => event.seq > afterSeq).slice(0, 1);
      const lastSeq = items.at(-1)?.seq ?? afterSeq;
      if (lastSeq === sampleEvents.length) queueMicrotask(() => setFinished(true));
      return { runId: `sample-${replay}`, runStatus: lastSeq === sampleEvents.length ? "SUCCEEDED" as const : "RUNNING" as const, items, lastSeq };
    },
  }), [replay]) as ReviewFlowApi;
  return <main className="page-stack" style={{ maxWidth: 1440, margin: "32px auto", padding: "0 24px" }}>
    <div className="page-header"><div><p className="page-header__eyebrow">로컬 샘플 기록</p><h1>마케팅 실시간 추론 경로 미리보기</h1><p>Agent와 DB를 연결하지 않고 저장된 예시 기록을 순서대로 보여줍니다.</p></div><button className="button button--secondary" type="button" onClick={() => { setFinished(false); setReplay((value) => value + 1); }}>처음부터 다시 재생</button></div>
    <section className="card"><h2>국산 견과류 믹스</h2><p>광고 문구: “매일 한 줌, 혈관 건강을 지켜 고혈압 예방에 도움을 줍니다”</p><InferenceTrace key={replay} reviewFlow={reviewFlow} runId={`sample-${replay}`} mode="marketing" adCopy="매일 한 줌, 혈관 건강을 지켜 고혈압 예방에 도움을 줍니다" hierarchies={finished ? [hierarchy] : []} /></section>
  </main>;
}
