import type { CandidateAudit } from "../../api/reviewFlowTypes";
import { chunkDisplayName } from "../../api/runEvents";
import { useChunkNames } from "./chunkNamesContext";
import { Icon } from "../ui/Icon";

/** 보고서에는 검색 순위가 가장 높았던 후보 3건만 보여 준다.
 *  팀 결정 12/14: 전체 건수·사유별 건수·빠진 이유는 표시하지 않음 (구체 사유는 추가 기능으로 보류) */
export const REJECTED_SHOWN = 3;

export function RejectedCandidates({ audit }: { audit?: CandidateAudit | null }) {
  const known = useChunkNames();
  if (!audit || audit.totalRejected === 0) return null;
  // 같은 후보가 여러 검색에서 빠졌으면 순위가 가장 높은 한 번만 보여 준다
  const best = new Map<string, CandidateAudit["rejectedCandidates"][number]>();
  for (const c of audit.rejectedCandidates) {
    const old = best.get(c.chunkId);
    if (!old || (c.rank ?? Number.MAX_SAFE_INTEGER) < (old.rank ?? Number.MAX_SAFE_INTEGER)) best.set(c.chunkId, c);
  }
  const top = [...best.values()]
    .sort((a, b) => (a.rank ?? Number.MAX_SAFE_INTEGER) - (b.rank ?? Number.MAX_SAFE_INTEGER))
    .slice(0, REJECTED_SHOWN);
  return <details className="rejected-candidates">
    <summary>탈락 후보</summary>
    <div className="rejected-candidates__table"><table aria-label="탈락 후보">
      <thead><tr><th>순위</th><th>후보</th></tr></thead>
      <tbody>{top.map((c, index) => <tr key={`${c.requestId}-${c.chunkId}-${c.stage}-${c.reasonCode}-${index}`}>
        <td>{c.rank ?? "–"}</td>
        <td><span className="rejected-candidates__kind">{c.target === "REFERENCE_CASE" ? "사례" : "법령"}</span> {chunkDisplayName(c.chunkId, known) || "이름 기록 없음"}{c.returned ? <small className="rejected-candidates__returned"><Icon name="link" size={12} strokeWidth={2} />검색에선 빠졌지만 연결 조항으로 최종 근거에 들어감</small> : null}</td>
      </tr>)}</tbody>
    </table></div>
  </details>;
}
