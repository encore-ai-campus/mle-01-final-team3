import { useState } from "react";
import type { AllowedAction } from "../../api/reviewFlowTypes";
import type { ReviewJudgment, ReviewStatus, ReviewWorkflowAction, ReviewWorkflowRole } from "../../types/domain";
import { Button } from "../ui/Button";

interface ReviewWorkflowActionsProps {
  reviewId: string;
  status: ReviewStatus;
  judgment: ReviewJudgment;
  role: ReviewWorkflowRole;
  onAction: (action: ReviewWorkflowAction, legalOpinion?: string) => void;
  onClose: () => void;
  pending?: boolean;
  allowedActions?: AllowedAction[];
  onAllowedAction?: (action: AllowedAction, legalOpinion?: string) => void;
}

export function ReviewWorkflowActions({ status, judgment, role, onAction, onClose, pending = false, allowedActions, onAllowedAction }: ReviewWorkflowActionsProps) {
  const [message, setMessage] = useState<string | null>(null);
  const [legalOpinion, setLegalOpinion] = useState("");
  const action = (next: ReviewWorkflowAction, label: string) => { setMessage(`${label} 처리를 진행했습니다.`); if (legalOpinion.trim()) onAction(next, legalOpinion); else onAction(next); };
  const allowedAction = (next: AllowedAction, label: string, opinion?: string) => { setMessage(`${label} 처리를 진행했습니다.`); if (onAllowedAction) onAllowedAction(next, opinion); else onAction(next as unknown as ReviewWorkflowAction, opinion); };
  const resultPendingNotice = judgment === "pending" ? <p className="field__hint" role="status">검토 결과를 불러오는 중입니다.</p> : null;

  if (allowedActions) {
    const has = (next: AllowedAction) => allowedActions.includes(next);
    const submitOpinion = () => {
      if (!legalOpinion.trim()) { setMessage("의견을 입력해 주세요."); return; }
      allowedAction("SEND_OPINION", "검토 의견 전송", legalOpinion.trim());
    };
    return <div className="workflow-actions">
      {has("RUN_RA") ? <Button onClick={() => allowedAction("RUN_RA", "AI 추천 요청")} disabled={pending}>{pending ? "처리 중..." : "AI 추천 요청"}</Button> : null}
      {has("RECHECK_SUGGESTION") ? <Button onClick={() => allowedAction("RECHECK_SUGGESTION", "재심의")} disabled={pending}>{pending ? "처리 중..." : "재심의"}</Button> : null}
      {has("DISMISS_SUGGESTION") ? <Button variant="secondary" onClick={() => allowedAction("DISMISS_SUGGESTION", "닫기")} disabled={pending}>닫기</Button> : null}
      {has("RETRY_RUN") ? <Button onClick={() => allowedAction("RETRY_RUN", "다시 검토")} disabled={pending}>{pending ? "처리 중..." : "다시 검토"}</Button> : null}
      {has("CANCEL") ? <Button variant="danger" onClick={() => allowedAction("CANCEL", "심의 취소")} disabled={pending}>{pending ? "처리 중..." : "심의 취소"}</Button> : null}
      {has("PUBLISH") ? <Button onClick={() => allowedAction("PUBLISH", "게시 및 완료")} disabled={pending}>게시 및 완료</Button> : null}
      {has("START_LEGAL_REVIEW") ? <Button onClick={() => allowedAction("START_LEGAL_REVIEW", "검토 시작")} disabled={pending}>검토 시작</Button> : null}
      {has("SEND_OPINION") ? <><label className="field"><span>의견 <span aria-hidden="true">*</span></span><textarea aria-label="의견" value={legalOpinion} onChange={(event) => setLegalOpinion(event.target.value)} required disabled={pending} /></label><Button onClick={submitOpinion} disabled={pending}>검토 의견 전송</Button></> : null}
      {allowedActions.length === 0 ? <p className="field__hint" role="status">현재 처리할 수 있는 작업이 없습니다.</p> : null}
      {pending ? <p role="status">처리 중입니다. 잠시만 기다려 주세요.</p> : message ? <p role="status">{message}</p> : null}
    </div>;
  }

  const legalReview = status === "legal-pending" || status === "legal-in-progress";
  if (legalReview && role === "legal") {
    const complete = (next: "complete-legal-needs-revision" | "complete-legal-continuable", label: string) => {
      if (!legalOpinion.trim()) { setMessage("의견을 입력해 주세요."); return; }
      action(next, label);
    };
    return <div className="workflow-actions"><label className="field"><span>의견 <span aria-hidden="true">*</span></span><textarea aria-label="의견" value={legalOpinion} onChange={(event) => setLegalOpinion(event.target.value)} required disabled={pending} /></label><div className="workflow-actions"><Button onClick={() => complete("complete-legal-needs-revision", "보완 필요")} disabled={pending}>보완 필요</Button><Button onClick={() => complete("complete-legal-continuable", "진행 가능")} disabled={pending}>진행 가능</Button><Button variant="secondary" onClick={() => action("close-review", "닫기")} disabled={pending}>닫기</Button></div>{message ? <p role="status">{message}</p> : null}</div>;
  }
  if (legalReview) return <div className="workflow-actions"><Button variant="secondary" onClick={onClose}>닫기</Button><p className="field__hint">법무팀 직원만 검토 결과를 처리할 수 있습니다.</p></div>;

  if (status === "completed") return <div className="workflow-actions"><Button variant="secondary" onClick={onClose}>닫기</Button></div>;
  if (status === "first-review-completed") return <div className="workflow-actions">{judgment === "approved" ? <p className="field__hint" role="status">법무팀 검토함에 자동 접수되었습니다.</p> : judgment === "rejected" ? <Button variant="danger" onClick={() => action("request-second-review", "2차 검토 요청")} disabled={pending}>2차 검토 요청</Button> : resultPendingNotice}<Button variant="secondary" onClick={onClose}>닫기</Button>{message ? <p role="status">{message}</p> : null}</div>;
  if (status === "second-review-completed") return <div className="workflow-actions">{judgment === "approved" ? <p className="field__hint" role="status">법무팀 검토함에 자동 접수되었습니다.</p> : judgment === "rejected" ? <Button variant="danger" onClick={() => action("delete-review", "삭제")} disabled={pending}>삭제</Button> : resultPendingNotice}<Button variant="secondary" onClick={onClose}>닫기</Button>{message ? <p role="status">{message}</p> : null}</div>;
  if (status === "legal-review" && role === "legal") return <div className="workflow-actions"><Button onClick={() => action("approve-legal", "승인")} disabled={pending}>승인</Button><Button variant="danger" onClick={() => action("reject-legal", "반려")} disabled={pending}>반려</Button><Button variant="secondary" onClick={onClose}>닫기</Button>{message ? <p role="status">{message}</p> : null}</div>;
  if (status === "legal-review") return <div className="workflow-actions"><Button variant="secondary" onClick={onClose}>닫기</Button><p className="field__hint">법무팀 직원만 승인 또는 반려할 수 있습니다.</p></div>;
  return <div className="workflow-actions"><Button variant="secondary" onClick={onClose}>닫기</Button>{message ? <p role="status">{message}</p> : null}</div>;
}
