import { Link } from "react-router-dom";
import type { LegalSubmissionDetail } from "../../api/reviewFlowTypes";

const statusText: Record<string, string> = { MAKING: "초안 만드는 중", FAILED: "초안 만들기 실패", DRAFT: "승인 대기", ACTIVE: "사용 중", OFF: "꺼짐" };

/** 보낸 의견 아래 사내 규칙 한 줄 (12/22 멘토링: 규칙이 생기는 시점을 보고서에서 알게).
 *  초안은 비슷한 의견이 2건 이상 모이면 자동으로 생긴다(GPT 비용 때문에 수동 등록은 두지 않음, 12/23 결정).
 *  이 건으로 만든 초안·규칙이 있으면 상태와 [보기], 없으면 언제 생기는지 안내한다 */
export function RuleRegister({ linked }: { linked: LegalSubmissionDetail["ruleDraft"] }) {
  if (linked === undefined) return null; // 예전 백엔드
  if (!linked) return <p className="rule-register rule-register--hint">비슷한 의견이 더 모이면 사내 규칙 초안이 자동으로 만들어집니다.</p>;
  return <p className="rule-register"><span className="rule-code">{linked.code ?? "초안"}</span>
    <span>이 의견으로 만든 사내 규칙 · {statusText[linked.status] ?? linked.status}</span><Link to={`/rules?rule=${encodeURIComponent(linked.ruleId)}`}>보기</Link></p>;
}
