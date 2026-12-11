import type { CandidateAudit } from "../../api/reviewFlowTypes";

const stages = { LEGAL_GUARD: "법령 조건 검사", NARROWING: "판정 후보 좁히기", FINAL_SELECTION: "최종 후보 선택",
  GRAPH_EXPANSION: "그래프 근거 확장", SOURCE_VERIFICATION: "원문 출처 검증" };
const reasons = { R012_CONDITION_NOT_MET: "건강기능식품 오인 조항의 적용 조건 미충족", PRODUCT_CONFLICT: "제품 분류와 조항 적용 조건 불일치",
  JUDGMENT_NARROWING: "좁힌 판정 후보 집합에서 제외", SELECTION_NOT_RETAINED: "최종 후보 선택에서 미채택", DUPLICATE: "이미 포함된 청크",
  CHUNK_NOT_FOUND: "현재 색인에 없는 청크", ORIGIN_NOT_SELECTED: "출발 근거가 최종 후보에 없음", OUT_OF_SCOPE: "검색 대상 범위 밖",
  CHUNK_TYPE_FILTERED: "청크 유형 조건 불일치", DATE_POLICY_EXCLUDED: "기준일·효력 조건 불일치", SOURCE_UNVERIFIABLE: "원문 출처 확인 실패",
  GRAPH_CANDIDATE_ERROR: "그래프 후보 처리 오류" };
const scores = { RETRIEVAL: "검색 점수", RRF: "순위 융합 점수", INHERITED: "출발 근거에서 물려받은 점수", NOT_SCORED: "점수 미산출" };
const sources = { original: "전체 범위 검색", judgment: "판정 후보 검색", graph: "그래프 제안" };

export function RejectedCandidates({ audit }: { audit?: CandidateAudit | null }) {
  if (!audit || audit.totalRejected === 0) return null;
  return <details className="rejected-candidates">
    <summary>탈락 후보 기록 ({audit.totalRejected}건)</summary>
    <p>검색된 후보와 그래프 제안의 단계별 제외 기록입니다. 같은 청크가 다른 경로로 최종 반환될 수 있습니다.</p>
    <p>순위는 해당 검색 경로에서 받은 값입니다. 점수 종류가 다르면 수치를 직접 비교할 수 없습니다.</p>
    {audit.truncated ? <p className="field__hint">전체 {audit.totalRejected}건 중 {audit.rejectedCandidates.length}건을 표시합니다.</p> : null}
    <div className="rejected-candidates__table"><table aria-label="탈락 후보 기록">
      <thead><tr><th>청크 ID</th><th>탈락 단계</th><th>사유 코드</th><th>당시 순위</th><th>당시 점수</th><th>다른 경로로 반환</th></tr></thead>
      <tbody>{audit.rejectedCandidates.map((c,index) => <tr key={`${c.requestId}-${c.chunkId}-${c.stage}-${c.reasonCode}-${index}`}>
        <td><code>{c.chunkId}</code>{c.originChunkId ? <small>출발 청크: {c.originChunkId}</small> : null}
          {c.requestId ? <small>검색 요청: {c.requestId}</small> : null}</td>
        <td>{stages[c.stage]}<small>{c.stage} · {sources[c.source]}</small></td>
        <td>{reasons[c.reasonCode]}<small>{c.reasonCode}</small></td>
        <td>{c.rank ?? "미산출"}</td>
        <td>{c.score ?? "미산출"}<small>{scores[c.scoreType]}</small></td>
        <td>{c.returned ? "예" : "아니요"}</td>
      </tr>)}</tbody>
    </table></div>
  </details>;
}
