import { createContext, useContext, useEffect, useState } from "react";
import { chunkNames, type ChunkNames } from "../../api/runEvents";
import type { ReviewFlowApi } from "../../api/reviewFlowApi";

const empty: ChunkNames = { names: new Map(), docTitles: new Map() };
/** 보고서 안에서 후보 번호 → 이름을 찾을 때 쓴다 (탈락 후보 기록 등) */
export const ChunkNamesContext = createContext<ChunkNames>(empty);
export const useChunkNames = () => useContext(ChunkNamesContext);

/** 심의 진행 기록을 한 번 읽어 후보 이름표를 만든다. 실패하면 이름 없이 보여 준다 */
export function useRunChunkNames(reviewFlow: Pick<ReviewFlowApi, "getRunEvents"> | null | undefined, runId: string | null | undefined): ChunkNames {
  const [known, setKnown] = useState<ChunkNames>(empty);
  useEffect(() => {
    if (!reviewFlow || typeof reviewFlow.getRunEvents !== "function" || !runId) return;
    let active = true;
    reviewFlow.getRunEvents(runId, 0).then((response) => { if (active) setKnown(chunkNames(response.items)); }).catch(() => undefined);
    return () => { active = false; };
  }, [reviewFlow, runId]);
  return known;
}
