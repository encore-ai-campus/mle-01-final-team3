import type { CheckFinding } from "../../types/domain";
import { Badge } from "../ui/Badge";
import { EvidenceCard } from "./EvidenceCard";
import { readableReason, withoutCopyPrefix } from "./evidenceFormat";

/** 보고서의 문장별 판정과 근거 목록 (보고서 본문·버전 비교가 함께 쓴다) */
export function ReportFindings({ findings, showPaths = false, onOpenLaw }: { findings: CheckFinding[]; showPaths?: boolean; onOpenLaw?: (provisionId: string) => void }) {
  return <div className="review-evidence__list">{findings.map((finding) => <article className="review-evidence__item" key={finding.id}><div className="finding-card__header"><Badge tone={finding.severity === "violation-suspected" ? "danger" : finding.severity === "ambiguous" ? "warning" : "success"}>{finding.severity === "violation-suspected" ? "위반 의심" : finding.severity === "ambiguous" ? "애매" : "안전"}</Badge><strong>{finding.phrase}</strong></div><p>{withoutCopyPrefix(readableReason(finding.reason, finding.evidence), finding.phrase)}</p><EvidenceCard finding={finding} showPaths={showPaths} onOpenLaw={onOpenLaw} /></article>)}</div>;
}
