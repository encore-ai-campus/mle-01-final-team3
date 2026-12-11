import type { EvidencePath } from "../../api/reviewFlowTypes";

export function EvidencePaths({ paths = [] }: { paths?: EvidencePath[] }) {
  if (paths.length === 0) return null;
  return <section className="retrieval-paths" aria-label="실제 탐색 경로">
    <h3>근거 탐색 경로</h3>
    <p>최종 인용 근거를 찾을 때 실제로 거친 검색·그래프 연결 기록입니다.</p>
    {paths.map((path, index) => <ol className="evidence-path" aria-label="근거 탐색 경로" key={`${path.originChunkId}-${path.targetChunkId}-${index}`}>
      {path.steps.map((step, i) => <li key={`${step.id}-${i}`} title={step.id} data-kind={step.kind}>
        {step.label}{step.kind === "CHUNK" ? <small className="retrieval-path-id">{step.id}</small> : null}
        {step.kind === "VIOLATION_TYPE" ? <small className="retrieval-path-id">코드: {step.code ?? step.id}{step.ruleVersion ? ` · 기준 버전: ${step.ruleVersion}` : ""}</small> : null}
        {step.kind === "RELATION" && step.fromId && step.toId ? <details className="retrieval-edge-details">
          <summary>{step.id} 관계 정보</summary>
          <code>{step.fromId} → {step.toId}</code>
          <small className="retrieval-path-id">탐색 방향: {step.direction === "INCOMING" ? "역방향" : "정방향"}</small>
        </details> : null}
      </li>)}
    </ol>)}
  </section>;
}
