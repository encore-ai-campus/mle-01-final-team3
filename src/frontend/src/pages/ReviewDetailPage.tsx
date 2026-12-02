import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import type { DataProvider } from "../types/api";
import type { AllowedAction } from "../api/reviewFlowTypes";
import { pollReviewRun } from "../api/runPolling";
import type { DataState, DecisionInput, ReviewDetail, ReviewTask, ReviewUpdateInput, ReviewWorkflowAction, ReviewWorkflowRole } from "../types/domain";
import { PageHeader } from "../components/layout/PageHeader";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { StateView } from "../components/ui/StateView";
import { ReportMeta } from "../components/domain/ReportMeta";
import { ReviewDecisionForm } from "../components/domain/ReviewDecisionForm";
import { PdfAction } from "../components/domain/PdfAction";
import { ReviewEvidencePanel } from "../components/domain/ReviewEvidencePanel";
import { ReviewFeedbackControls } from "../components/domain/ReviewFeedbackControls";
import { ReviewReportTabs } from "../components/domain/ReviewReportTabs";
import { ReviewEditForm } from "../components/domain/ReviewEditForm";
import { ReviewWorkflowActions } from "../components/domain/ReviewWorkflowActions";
import { reportStagesForStatus } from "../components/domain/reviewStageNavigationData";

export function ReviewDetailPage({ provider, workflowRole = "unknown" }: { provider: DataProvider; workflowRole?: ReviewWorkflowRole }) {
  const { reviewId = "" } = useParams();
  const { search } = useLocation();
  const navigate = useNavigate();
  const editMode = new URLSearchParams(search).get("edit") === "true";
  const [state, setState] = useState<DataState<ReviewDetail>>({ status: "loading" });
  const [mutation, setMutation] = useState<DataState<ReviewDetail> | null>(null);
  const [editMutation, setEditMutation] = useState<DataState<ReviewTask> | null>(null);
  const [backendError, setBackendError] = useState<string | null>(null);
  const startRequested = useRef(false);
  const load = useCallback(() => { setBackendError(null); setState({ status: "loading" }); void provider.getReviewDetail(reviewId).then(setState); }, [provider, reviewId]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (provider.reviewFlow || state.status !== "ready" || workflowRole !== "legal" || state.data.status !== "legal-pending" || startRequested.current) return;
    startRequested.current = true;
    setMutation({ status: "loading" });
    void provider.performReviewAction({ reviewId, action: "start-legal-review", role: workflowRole }).then((result) => { setMutation(result); if (result.status === "ready") setState(result); });
  }, [provider, reviewId, state, workflowRole]);
  const refreshAfterRun = useCallback(async (runId: string) => {
    if (!provider.reviewFlow) return;
    const run = await pollReviewRun(provider.reviewFlow.getRun.bind(provider.reviewFlow), runId);
    if (run.runStatus === "FAILED") {
      setBackendError(run.error?.message ?? "검토 실행에 실패했습니다.");
      return;
    }
    setState({ status: "loading" });
    setState(await provider.getReviewDetail(reviewId));
  }, [provider, reviewId]);
  useEffect(() => {
    if (!provider.reviewFlow || state.status !== "ready" || !state.data.latestRunId || (state.data.runStatus !== "QUEUED" && state.data.runStatus !== "RUNNING")) return;
    const controller = new AbortController();
    void pollReviewRun(provider.reviewFlow.getRun.bind(provider.reviewFlow), state.data.latestRunId, { signal: controller.signal }).then((run) => {
      if (run.runStatus === "FAILED") setBackendError(run.error?.message ?? "검토 실행에 실패했습니다.");
      else void load();
    }).catch((error: unknown) => { if (error instanceof Error && error.name !== "AbortError") setBackendError(error.message); });
    return () => controller.abort();
  }, [load, provider, state]);
  const submitDecision = (input: DecisionInput) => { setMutation({ status: "loading" }); void provider.submitDecision(input).then((result) => { setMutation(result); if (result.status === "ready") setState(result); }); };
  const performAction = (action: ReviewWorkflowAction, legalOpinion?: string) => { setMutation({ status: "loading" }); void provider.performReviewAction({ reviewId, action, role: workflowRole, legalOpinion }).then((result) => { setMutation(result); if (result.status === "ready") { if (action === "delete-review" || action === "complete-legal-approved" || action === "complete-legal-rejected" || action === "complete-legal-needs-revision" || action === "complete-legal-continuable" || action === "close-review") navigate(`/reviews${search}`); else setState(result); } }); };
  const performBackendAction = useCallback(async (action: AllowedAction, legalOpinion?: string) => {
    if (!provider.reviewFlow || state.status !== "ready") return;
    setBackendError(null);
    try {
      if (action === "DISMISS_SUGGESTION") {
        const suggestionRunId = state.data.suggestion?.runId;
        if (!suggestionRunId) throw new Error("확인할 추천 문구가 없습니다.");
        await provider.reviewFlow.dismissSuggestion(reviewId, suggestionRunId);
        await load();
        return;
      }
      if (action === "START_LEGAL_REVIEW") {
        const submissionId = state.data.legal?.submissionId;
        if (!submissionId) throw new Error("법무 검토 요청을 찾을 수 없습니다.");
        await provider.reviewFlow.startLegalReview(submissionId);
        await load();
        return;
      }
      if (action === "SEND_OPINION") {
        const submissionId = state.data.legal?.submissionId;
        if (!submissionId || !legalOpinion?.trim()) throw new Error("법무 검토 의견을 입력해 주세요.");
        await provider.reviewFlow.sendLegalOpinion(submissionId, legalOpinion.trim());
        await load();
        return;
      }
      if (action === "CANCEL" || action === "PUBLISH") {
        await provider.reviewFlow.closeReview(reviewId, action === "PUBLISH" ? "PUBLISHED" : "CANCELED");
        navigate(`/reviews${search}`);
        return;
      }
      let accepted;
      if (action === "RUN_RA") accepted = await provider.reviewFlow.requestRecommendation(reviewId);
      else if (action === "RECHECK_SUGGESTION") {
        const suggestionRunId = state.data.suggestion?.runId;
        if (!suggestionRunId) throw new Error("확인할 추천 문구가 없습니다.");
        accepted = await provider.reviewFlow.recheckSuggestion(reviewId, suggestionRunId);
      } else if (action === "RETRY_RUN") {
        if (!state.data.latestRunId) throw new Error("재시도할 실행을 찾을 수 없습니다.");
        accepted = await provider.reviewFlow.retryRun(state.data.latestRunId);
      } else {
        throw new Error("현재 화면에서 처리할 수 없는 작업입니다.");
      }
      await refreshAfterRun(accepted.runId);
    } catch (error) {
      setBackendError(error instanceof Error ? error.message : "검토 작업을 처리하지 못했습니다.");
    }
  }, [load, provider, refreshAfterRun, reviewId, state]);
  const detailSearch = () => { const params = new URLSearchParams(search); params.delete("edit"); const query = params.toString(); return query ? `?${query}` : ""; };
  const saveEdit = (input: ReviewUpdateInput) => { setEditMutation({ status: "loading" }); void provider.updateReview(reviewId, input).then((result) => { setEditMutation(result); if (result.status === "ready") { navigate(`/reviews/${reviewId}${detailSearch()}`, { replace: true }); void provider.getReviewDetail(reviewId).then(setState); } }); };
  return <div className="page-stack"><PageHeader eyebrow="REVIEW DETAIL" title="검토 보고서" description="보고서 원문과 처리 상태를 확인합니다." actions={<><Link className="button button--secondary" to={`/reviews${search}`}>검토함으로 돌아가기</Link>{state.status === "ready" ? <PdfAction pdfUrl={provider.reviewFlow ? null : state.data.pdfUrl} download={provider.reviewFlow && state.data.report ? () => provider.reviewFlow!.downloadReport(reviewId, workflowRole === "legal" ? state.data.legal?.submissionId : undefined) : undefined} filename={`review-report-${reviewId}.pdf`} /> : null}</>} />{state.status !== "ready" ? <StateView state={state} onRetry={load} /> : <>{editMode ? <ReviewEditForm detail={state.data} pending={editMutation?.status === "loading"} onSave={saveEdit} onCancel={() => navigate(`/reviews/${reviewId}${detailSearch()}`, { replace: true })} /> : null}{editMutation?.status === "error" ? <div className="inline-error" role="alert">{editMutation.error.message}</div> : null}{editMutation?.status === "ready" ? <div className="success-banner" role="status">보고서 정보가 저장되었습니다.</div> : null}<Card><h2>{state.data.title}</h2><p className="report-copy">{state.data.copy}</p>{state.data.attachments.length > 0 ? <ul>{state.data.attachments.map((attachment) => <li key={attachment}>{attachment}</li>)}</ul> : <p>첨부파일이 없습니다.</p>}</Card><ReportMeta detail={state.data} />{state.data.report ? <ReviewReportTabs provider={provider} reviewId={reviewId} stages={reportStagesForStatus(state.data.status, state.data.report)} activeReport={state.data.report} /> : null}<ReviewEvidencePanel detail={state.data} /><ReviewFeedbackControls />{backendError ? <div className="inline-error" role="alert">{backendError}</div> : null}{mutation?.status === "error" ? <div className="inline-error" role="alert">{mutation.error.message}</div> : null}{state.data.report && state.data.canDecide ? <ReviewWorkflowActions reviewId={reviewId} status={state.data.status} judgment={state.data.judgment} role={workflowRole} allowedActions={state.data.allowedActions} onAllowedAction={performBackendAction} onAction={performAction} onClose={() => navigate(`/reviews${search}`)} pending={mutation?.status === "loading"} /> : <ReviewDecisionForm detail={state.data} onSubmit={submitDecision} pending={mutation?.status === "loading"} />}{mutation?.status === "ready" ? <div className="success-banner" role="status">처리가 완료되었습니다. <Button variant="ghost" onClick={() => navigate(`/reviews${search}`)}>검토함으로 이동</Button></div> : null}</>}</div>;
}
