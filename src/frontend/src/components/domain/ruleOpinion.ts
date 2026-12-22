import type { RuleCheckResult } from "../../api/reviewFlowTypes";

/** [이 규칙으로 의견 쓰기]로 채우는 글. 의견은 마케팅과 챗봇에 전달되므로 사내 규칙 번호와 문장은 넣지 않는다 (팀 원칙) */
export function ruleOpinion(result: RuleCheckResult): string {
  const found = [...new Set(result.matches.map((match) => `“${match.text}”`))].join(", ");
  const law = result.lawRefs.length ? `${result.lawRefs.join(", ")}에 해당할 수 있어 ` : "";
  return `${found} 표현은 ${law}수정이 필요합니다.\n해당 표현을 빼고 다시 심의 받아 주세요.`;
}
