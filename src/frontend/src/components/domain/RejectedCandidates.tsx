import type { CandidateAudit } from "../../api/reviewFlowTypes";
import { chunkDisplayName, nodeName, type ChunkNames } from "../../api/runEvents";
import { useChunkNames } from "./chunkNamesContext";
import { InfoTip } from "../ui/InfoTip";

/** 보고서에는 검색 순위가 가장 높았던 후보 3건만 보여 준다.
 *  팀 결정 12/14: 전체 건수·사유별 건수·빠진 이유는 표시하지 않음 (구체 사유는 추가 기능으로 보류) */
export const REJECTED_SHOWN = 3;

type Candidate = CandidateAudit["rejectedCandidates"][number];
const rankOf = (c: Candidate) => c.rank ?? Number.MAX_SAFE_INTEGER;
/** 적용 대상이 아닌 문서(제품 분류·조건이 안 맞아 처음에 걸러짐). 검색 순위가 높아도 뒤로 보낸다 */
const outOfScope = (c: Candidate) => c.stage === "LEGAL_GUARD";

/** 감사 기록에 문서 이름·위치가 있으면 그것을 먼저 쓰고, 없으면 진행 기록에서 찾은 이름을 쓴다 */
function withAuditNames(known: ChunkNames, candidates: Candidate[]): ChunkNames {
  const names = new Map(known.names);
  const docTitles = new Map(known.docTitles);
  for (const c of candidates) {
    if (c.title) docTitles.set(c.chunkId.split(":")[0], c.title);
    if (c.label) names.set(c.chunkId, nodeName({ chunkId: c.chunkId, label: c.label, title: c.title ?? undefined }, undefined, true));
  }
  return { ...known, names, docTitles };
}

export function RejectedCandidates({ audit }: { audit?: CandidateAudit | null }) {
  const trace = useChunkNames();
  if (!audit || audit.totalRejected === 0) return null;
  const known = withAuditNames(trace, audit.rejectedCandidates);
  // 같은 후보가 여러 검색에서 빠졌으면 순위가 가장 높은 한 번만 보여 준다
  // 적용 대상이 아닌 문서(LEGAL_GUARD)는 다른 후보 뒤로 보내고, 빈자리를 채울 때만 "적용 대상 아님"을 붙여 보인다
  const best = new Map<string, Candidate>();
  for (const c of audit.rejectedCandidates) {
    const old = best.get(c.chunkId);
    if (!old || (outOfScope(old) && !outOfScope(c)) || (outOfScope(old) === outOfScope(c) && rankOf(c) < rankOf(old))) best.set(c.chunkId, c);
  }
  // 12/29: 쪽 번호를 숨기는 화면에선 같은 문서의 다른 쪽이 같은 이름으로 겹쳐 보인다. 같은 이름은 순위가 높은 한 번만 두고 다음 후보로 채운다
  const shownNames = new Set<string>();
  const top = [...best.values()]
    .sort((a, b) => Number(outOfScope(a)) - Number(outOfScope(b)) || rankOf(a) - rankOf(b))
    .filter((c) => {
      const name = chunkDisplayName(c.chunkId, known);
      if (!name) return true;
      if (shownNames.has(name)) return false;
      shownNames.add(name);
      return true;
    })
    .slice(0, REJECTED_SHOWN);
  return <details className="rejected-candidates">
    <summary>탈락 후보</summary>
    <div className="rejected-candidates__table"><table aria-label="탈락 후보">
      <thead><tr><th>순위</th><th>후보</th></tr></thead>
      <tbody>{top.map((c, index) => <tr key={`${c.requestId}-${c.chunkId}-${c.stage}-${c.reasonCode}-${index}`}>
        <td>{c.rank ?? "–"}{c.returned ? <InfoTip icon="link" side="right" label="연결 조항으로 최종 근거에 들어감" text="검색 순위에선 빠졌지만 연결 조항으로 최종 근거에 들어감" /> : null}</td>
        <td><span className="rejected-candidates__kind">{c.target === "REFERENCE_CASE" ? "사례" : "법령"}</span> {chunkDisplayName(c.chunkId, known) || "이름 기록 없음"}{outOfScope(c) ? <span className="rejected-candidates__scope">적용 대상 아님</span> : null}</td>
      </tr>)}</tbody>
    </table></div>
  </details>;
}
