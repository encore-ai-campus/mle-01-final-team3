import type { EvidenceHierarchy } from "../../api/reviewFlowTypes";
import { hierarchyTrail } from "./evidenceFormat";

/** 근거가 속한 문서·상위 조항을 한 줄로 (내부 ID는 보이지 않는다) */
export function EvidenceHierarchyPanel({ hierarchy }: { hierarchy?: EvidenceHierarchy | null }) {
  if (!hierarchy || hierarchy.nodes.length === 0) return null;
  return <section className="evidence-hierarchy" aria-label="법령 소속 계층">
    <span className="evidence-hierarchy__label">소속</span>
    <ol>{hierarchyTrail(hierarchy).map((name) => <li key={name}>{name}</li>)}</ol>
    {!hierarchy.complete ? <small>일부 상위 조항을 확인하지 못했습니다.</small> : null}
  </section>;
}
