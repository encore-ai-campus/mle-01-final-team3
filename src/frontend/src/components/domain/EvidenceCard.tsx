import type { CheckFinding } from "../../types/domain";
import { EvidencePaths } from "./EvidencePaths";
import { EvidenceHierarchyPanel } from "./EvidenceHierarchyPanel";
import { RejectedCandidates } from "./RejectedCandidates";

export function EvidenceCard({ finding }: { finding: CheckFinding }) {
  return (
    <div className="evidence-card">
      <EvidencePaths paths={finding.evidencePaths} />
      <RejectedCandidates audit={finding.candidateAudit} />
      {finding.violationCode ? <p className="evidence-card__violation">위반 유형: {finding.violationCode}</p> : null}
      <div>
        <h3>근거</h3>
        {finding.evidence.length > 0 ? (
          <ul>
            {finding.evidence.map((item) => (
              <li key={item.evidenceId ?? `${item.label}-${item.source}`}>
                {item.href ? <a href={item.href} target="_blank" rel="noopener noreferrer">{item.label}</a> : <strong>{item.label}</strong>}
                <span>{item.source}</span>
                {item.lawText ? <p>{item.lawText}</p> : null}
                {item.noticeNo ? <span>고시 번호: {item.noticeNo}</span> : null}
                {item.effectiveDate ? <span>시행일: {item.effectiveDate}</span> : null}
                {item.sourcePage != null ? <span>페이지: {item.sourcePage}</span> : null}
                {item.sourceSpan ? <span>원문 위치: {item.sourceSpan}</span> : null}
                {item.documentVersion ? <span>문서 버전: {item.documentVersion}</span> : null}
                <EvidenceHierarchyPanel hierarchy={item.hierarchy} />
              </li>
            ))}
          </ul>
        ) : <p>근거 자료가 없습니다.</p>}
      </div>
      {finding.referenceCases && finding.referenceCases.length > 0 ? (
        <div>
          <h3>참고 사례</h3>
          <ul>
            {finding.referenceCases.map((item) => (
              <li key={`${item.title}-${item.summary}`}>
                <strong>{item.title}</strong>
                <span>{item.summary}</span>
                {item.caseRef ? <span>사례 번호: {item.caseRef}</span> : null}
                {item.caseDate ? <span>사례 일자: {item.caseDate}</span> : null}
                {item.url ? (
                  <a href={item.url} target="_blank" rel="noopener noreferrer">
                    원문 보기{item.sourcePage != null ? ` (${item.sourcePage}쪽)` : ""}
                  </a>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <div>
        <h3>대안 문구</h3>
        {finding.alternatives.length > 0 ? (
          <ul>{finding.alternatives.map((alternative) => <li key={alternative}>{alternative}</li>)}</ul>
        ) : <p>적용할 대안 문구가 없습니다.</p>}
      </div>
    </div>
  );
}
