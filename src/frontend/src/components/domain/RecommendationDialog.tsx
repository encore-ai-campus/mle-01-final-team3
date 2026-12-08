import { Dialog } from "../ui/Dialog";
import { Button } from "../ui/Button";

interface RecommendationDialogProps {
  open: boolean;
  reportTitle?: string;
  recommendation: string;
  pending?: boolean;
  onRequestCheck: () => void;
  onClose: () => void;
}

export function RecommendationDialog({ open, reportTitle, recommendation, pending = false, onRequestCheck, onClose }: RecommendationDialogProps) {
  return (
    <Dialog
      open={open}
      title="AI 추천 문구"
      description="부적합 사유를 반영해 만든 문구입니다."
      onClose={onClose}
    >
      {reportTitle ? <p className="marketing-dialog-summary">{reportTitle} · 부적합</p> : null}
      <div className="recommendation-dialog__copy">
        <span className="page-header__eyebrow">추천 광고 문구</span>
        <p>{recommendation}</p>
      </div>
      <p>이 문구로 재심의하시겠습니까?</p>
      <div className="workflow-actions">
        <Button onClick={onRequestCheck} disabled={pending}>{pending ? "재심의 중..." : "재심의"}</Button>
        <Button variant="secondary" onClick={onClose} disabled={pending}>닫기</Button>
      </div>
    </Dialog>
  );
}
