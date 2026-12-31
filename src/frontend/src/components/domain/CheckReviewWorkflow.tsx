import { useCallback, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import type { CheckDataProvider } from "../../types/api";
import type { CheckInput, CheckRecommendationResult, CheckResult, CheckStartResult, DataState, ReviewReport } from "../../types/domain";
import { withRouteContext } from "../../utils/routeContext";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { ReviewReportPanel } from "./ReviewReportPanel";
import { RecommendationDialog } from "./RecommendationDialog";
import { Dialog } from "../ui/Dialog";
import { useReviewToast } from "../ui/reviewToastContext";

interface CheckReviewWorkflowProps {
  result: CheckResult;
  provider: CheckDataProvider;
}

export function CheckReviewWorkflow({ result, provider }: CheckReviewWorkflowProps) {
  const navigate = useNavigate();
  const { showToast } = useReviewToast();
  const { search } = useLocation();
  const [mutation, setMutation] = useState<DataState<CheckResult> | null>(null);
  const [recommendationState, setRecommendationState] = useState<DataState<CheckRecommendationResult> | null>(result.allowedActions?.includes("RECHECK_SUGGESTION") && result.recommendations?.[0] ? { status: "ready", data: { checkId: result.id, recommendations: result.recommendations, selectedRecommendation: result.recommendations[0] } } : null);
  const [recheckState, setRecheckState] = useState<DataState<CheckStartResult> | null>(null);
  const [recommendationOpen, setRecommendationOpen] = useState(false);
  const [cancelOpen, setCancelOpen] = useState(false);
  const judgment = result.marketingJudgment ?? (result.findings.some((finding) => finding.severity === "violation-suspected") ? "rejected" : "approved");
  const recommendedCopy = recommendationState?.status === "ready" ? recommendationState.data.selectedRecommendation : null;
  const report = useMemo<ReviewReport>(() => ({
    stage: "marketing",
    title: "[마케팅]광고 문구 검토 보고서",
    summary: "광고 문구 검사 Agent가 생성한 마케팅 검토 결과입니다.",
    sections: [
      { label: "검토 결과", value: judgment === "approved" ? "적합" : "부적합" },
      { label: "광고 문구", value: result.copy },
      { label: "검토 안내", value: judgment === "approved" ? "법무팀 검토를 자동으로 요청합니다." : "추천 광고 문구를 확인하거나 심의를 취소할 수 있습니다." },
      ...(judgment === "rejected" && recommendedCopy ? [{ label: "추천 광고 문구", value: recommendedCopy }] : []),
    ],
    references: [],
  }), [judgment, recommendedCopy, result.copy]);

  const close = useCallback(() => navigate(withRouteContext("/reviews", search)), [navigate, search]);
  const runMarketingAction = useCallback(async (action: "request-legal-review" | "cancel-review") => {
    setMutation({ status: "loading" });
    const next = await provider.performMarketingAction({ checkId: result.id, reviewId: result.reviewId ?? "", action });
    setMutation(next);
    if (next.status === "ready") { showToast("success", action === "cancel-review" ? "심의를 취소했습니다." : "처리가 완료되었습니다."); close(); }
    else if (next.status === "error") showToast("error", next.error.message);
    else if (next.status === "not-configured") showToast("error", next.message);
  }, [close, provider, result.id, result.reviewId, showToast]);
  const requestRecommendation = async () => {
    setRecommendationState({ status: "loading" });
    const next = await provider.requestRecommendation(result.id);
    setRecommendationState(next);
    if (next.status === "ready") { setRecommendationOpen(true); showToast("success", "AI 추천 문구가 생성되었습니다."); }
    else if (next.status === "error") showToast("error", `추천 문구 생성 중 문제가 발생했습니다. 다시 시도해 주세요. ${next.error.message}`);
    else if (next.status === "not-configured") showToast("error", next.message);
  };
  const requestAdCheck = async () => {
    const recommendation = recommendationState?.status === "ready" ? recommendationState.data.selectedRecommendation : "";
    if (!recommendation) return;
    const input: CheckInput = { title: result.title, productType: result.productType, ingredient: result.ingredient, netWeight: result.netWeight, shelfLife: result.shelfLife, channel: result.channel, copy: recommendation, attachments: result.attachments };
    setRecheckState({ status: "loading" });
    const next = await provider.requestAdCheck(input, result.id);
    if (next.status === "ready") {
      setRecheckState(null);
      setRecommendationOpen(false);
      showToast("info", "재심의를 요청했습니다.");
      navigate(withRouteContext(`/checks/${next.data.checkId}`, search), { state: { reviewNoticePending: true } });
    } else {
      setRecheckState(next);
      if (next.status === "error") showToast("error", next.error.message);
      else if (next.status === "not-configured") showToast("error", next.message);
    }
  };
  const busy = mutation?.status === "loading" || recommendationState?.status === "loading" || recheckState?.status === "loading";
  const canceled = result.closeType === "CANCELED";
  const canCancel = result.allowedActions ? result.allowedActions.includes("CANCEL") : true;
  const canRecommend = result.allowedActions ? result.allowedActions.includes("RUN_RA") : true;
  const canRecheck = result.allowedActions?.includes("RECHECK_SUGGESTION") ?? false;
  const otherAuthor = judgment === "rejected" && !canceled && result.allowedActions?.length === 0 && result.runStatus === "SUCCEEDED";

  return (
    <>
      <Card className="check-review-workflow">
        <div className="section-heading">
          <div><h3>{report.title}</h3><p>검토 결과를 확인하고 다음 업무를 진행하세요.</p></div>
          <Badge tone={judgment === "approved" ? "success" : "danger"}>{judgment === "approved" ? "적합" : "부적합"}</Badge>
        </div>
        <ReviewReportPanel report={report} />
        <div className="marketing-report-footer">
          {canceled ? <p role="status">취소한 심의입니다. 다시 진행할 수 없고, 검토함에 '취소됨'으로 남습니다.</p>
            : judgment === "approved" ? <p role="status">적합 보고서가 법무팀 검토함에 자동 접수되었습니다.</p>
            : otherAuthor ? <p role="status">다른 담당자가 작성한 보고서입니다. AI 추천 요청, 심의 취소는 작성자만 할 수 있습니다.</p>
            : <p role="status">{recommendationState?.status === "loading" ? "추천 문구를 생성하고 있습니다. 잠시만 기다려 주세요." : "[AI 추천 요청]을 누르면 추천 문구를 보여 드립니다. 확인 후 재심의할 수 있습니다."}</p>}
          <div className="workflow-actions">
            <Button variant="secondary" onClick={() => close()} disabled={busy}>이전</Button>
            {judgment === "rejected" && !canceled ? canRecheck ? <Button onClick={() => setRecommendationOpen(true)} disabled={busy}>AI 추천 문구 보기</Button> : <><Button variant="danger" onClick={() => setCancelOpen(true)} disabled={!canCancel || busy}>심의 취소</Button><Button onClick={() => void requestRecommendation()} disabled={!canRecommend || busy}>{recommendationState?.status === "loading" ? "추천 문구 생성 중..." : "AI 추천 요청"}</Button></> : null}
          </div>
          {otherAuthor ? <small>작성자({result.authorName ?? "담당자"})만 할 수 있습니다.</small> : null}
        </div>
      </Card>
      <RecommendationDialog open={recommendationOpen && recommendationState?.status === "ready"} reportTitle={result.title} recommendation={recommendationState?.status === "ready" ? recommendationState.data.selectedRecommendation : ""} pending={recheckState?.status === "loading"} onRequestCheck={() => void requestAdCheck()} onClose={() => setRecommendationOpen(false)} />
      <Dialog open={cancelOpen} title="심의를 취소하시겠습니까?" description="취소한 심의는 검토함에 '취소됨'으로 남고, 다시 진행할 수 없습니다." onClose={() => { if (!busy) setCancelOpen(false); }}>
        <p className="marketing-dialog-summary">{result.title} · 부적합</p><div className="workflow-actions"><Button variant="secondary" onClick={() => setCancelOpen(false)} disabled={busy}>닫기</Button><Button variant="danger" onClick={() => void runMarketingAction("cancel-review")} disabled={busy}>{mutation?.status === "loading" ? "심의 취소 중..." : "심의 취소"}</Button></div>
      </Dialog>
    </>
  );
}
