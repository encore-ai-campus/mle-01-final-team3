import { useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { withRouteContext } from "../utils/routeContext";
import { AuthContext } from "../auth/context";
import type { DataProvider } from "../types/api";
import type { AllowedAction } from "../api/reviewFlowTypes";
import { pollReviewRun } from "../api/runPolling";
import { toApiError } from "../api/errors";
import type { DataState, DecisionInput, ReviewDetail, ReviewTask, ReviewUpdateInput, ReviewWorkflowAction, ReviewWorkflowRole } from "../types/domain";
import { PageHeader } from "../components/layout/PageHeader";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { StateView } from "../components/ui/StateView";
import { ReportMeta } from "../components/domain/ReportMeta";
import { ReviewDecisionForm } from "../components/domain/ReviewDecisionForm";
import { PdfAction } from "../components/domain/PdfAction";
import { ReviewEvidencePanel } from "../components/domain/ReviewEvidencePanel";
import { ReviewAttachments } from "../components/domain/ReviewAttachments";
import { ReviewReportTabs } from "../components/domain/ReviewReportTabs";
import { ReviewEditForm } from "../components/domain/ReviewEditForm";
import { ReviewWorkflowActions } from "../components/domain/ReviewWorkflowActions";
import { Dialog } from "../components/ui/Dialog";
import { useReviewToast } from "../components/ui/reviewToastContext";
import { reportStagesForStatus } from "../components/domain/reviewStageNavigationData";
import { Icon } from "../components/ui/Icon";
import { BackendReportSheet } from "../components/domain/BackendReportSheet";
import { ReportWithVersions } from "../components/domain/ReportWithVersions";
import { decisionLabel, reportFilename } from "../components/domain/reportFormat";
import { SuggestionChatDialog } from "../components/domain/SuggestionChatDialog";
import { toSuggestionChatReview } from "../components/domain/suggestionChatReview";
import { createSuggestionChatApi, toRestoredTurns } from "../api/restSuggestionChat";


export function ReviewDetailPage({ provider, workflowRole = "unknown" }: { provider: DataProvider; workflowRole?: ReviewWorkflowRole }) {
  const me = useContext(AuthContext)?.user?.userId ?? null;
  const { reviewId = "" } = useParams();
  const { search } = useLocation();
  const navigate = useNavigate();
  const { showToast } = useReviewToast();
  const editMode = new URLSearchParams(search).get("edit") === "true";
  const [state, setState] = useState<DataState<ReviewDetail>>({ status: "loading" });
  const [mutation, setMutation] = useState<DataState<ReviewDetail> | null>(null);
  const [editMutation, setEditMutation] = useState<DataState<ReviewTask> | null>(null);
  const [backendPending, setBackendPending] = useState(false);
  const [pendingAction, setPendingAction] = useState<AllowedAction | null>(null);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [publishOpen, setPublishOpen] = useState(false);
  const [publishedText, setPublishedText] = useState("");
  const [publishError, setPublishError] = useState("");
  const [suggestionOpen, setSuggestionOpen] = useState(false);
  const [chatStatus, setChatStatus] = useState({ running: false, hasSuggestion: false });
  const startRequested = useRef(false);
  const load = useCallback(() => { setState({ status: "loading" }); void provider.getReviewDetail(reviewId).then(setState); }, [provider, reviewId]);
  /** 화면을 비우지 않고 다시 읽는다. 추천 창의 대화가 사라지지 않게 한다. */
  const refreshSilently = useCallback(() => { void provider.getReviewDetail(reviewId).then((next) => { if (next.status === "ready") setState(next); }); }, [provider, reviewId]);
  const chatApi = useMemo(() => createSuggestionChatApi(provider.reviewFlow, reviewId), [provider.reviewFlow, reviewId]);
  const loadVersions = useCallback(() => provider.reviewFlow ? provider.reviewFlow.getReviewVersions(reviewId) : Promise.reject(new Error("버전 이력을 조회할 수 없습니다.")), [provider.reviewFlow, reviewId]);
  const closeChat = useCallback(() => setSuggestionOpen(false), []);
  useEffect(() => { load(); }, [load]);
  // 심의가 실패로 끝났으면(가드레일 차단 등) 실패 사유를 읽어 "근거 없음" 대신 그 사유를 보여 준다
  const failedRunId = state.status === "ready" && state.data.runStatus === "FAILED" ? state.data.latestRunId ?? null : null;
  const [runError, setRunError] = useState<{ runId: string; message: string } | null>(null);
  useEffect(() => {
    if (!failedRunId || !provider.reviewFlow) return;
    let active = true;
    provider.reviewFlow.getRun(failedRunId).then((run) => { if (active && run.error) setRunError({ runId: failedRunId, message: run.error.message }); }, () => undefined);
    return () => { active = false; };
  }, [failedRunId, provider.reviewFlow]);
  useEffect(() => {
    if (provider.reviewFlow || state.status !== "ready" || workflowRole !== "legal" || state.data.status !== "legal-pending" || startRequested.current) return;
    startRequested.current = true;
    setMutation({ status: "loading" });
    void provider.performReviewAction({ reviewId, action: "start-legal-review", role: workflowRole }).then((result) => { setMutation(result); if (result.status === "ready") { setState(result); showToast("success", "법무 검토를 시작했습니다."); } else if (result.status === "error") showToast("error", result.error.message); else if (result.status === "not-configured") showToast("error", result.message); });
  }, [provider, reviewId, showToast, state, workflowRole]);
  const refreshAfterRun = useCallback(async (runId: string, action?: AllowedAction) => {
    if (!provider.reviewFlow) return;
    const run = await pollReviewRun(provider.reviewFlow.getRun.bind(provider.reviewFlow), runId);
    if (run.runStatus === "FAILED") {
      setState(await provider.getReviewDetail(reviewId));
      showToast("error", action === "RUN_RA" ? `추천 문구 생성 중 문제가 발생했습니다. 다시 시도해 주세요. ${run.error?.message ?? ""}` : run.error?.message ?? "검토 실행에 실패했습니다.");
      return;
    }
    setState({ status: "loading" });
    const next = await provider.getReviewDetail(reviewId);
    setState(next);
    if (next.status === "ready") {
      if (action === "RUN_RA" || run.stage === "RA_SUGGEST") {
        if (next.data.suggestion) { setSuggestionOpen(true); showToast("success", "AI 추천 문구가 생성되었습니다."); }
        else showToast("error", "AI 추천 문구가 응답에 없습니다.");
      }
      else if (next.data.backendReport) showToast("success", `${next.data.backendReport.version}차 심의 결과가 검토함에 저장되었습니다.`);
    }
  }, [provider, reviewId, showToast]);
  useEffect(() => {
    if (!provider.reviewFlow || state.status !== "ready" || !state.data.latestRunId || (state.data.runStatus !== "QUEUED" && state.data.runStatus !== "RUNNING")) return;
    // 추천 문구 실행은 추천 창이 기다린다
    if (state.data.suggestionHistory?.some((entry) => entry.runId === state.data.latestRunId)) return;
    const controller = new AbortController();
    void pollReviewRun(provider.reviewFlow.getRun.bind(provider.reviewFlow), state.data.latestRunId, { signal: controller.signal }).then((run) => {
      if (run.runStatus === "FAILED") {
        void provider.getReviewDetail(reviewId).then((next) => {
          if (controller.signal.aborted) return;
          setState(next);
          showToast("error", run.error?.message ?? "검토 실행에 실패했습니다.");
        });
      } else void provider.getReviewDetail(reviewId).then((next) => {
        if (controller.signal.aborted) return;
        setState(next);
        if (next.status === "ready" && next.data.backendReport) showToast("success", `${next.data.backendReport.version}차 심의 결과가 검토함에 저장되었습니다.`);
      });
    }).catch((error: unknown) => { if (error instanceof Error && error.name !== "AbortError") showToast("error", error.message); });
    return () => controller.abort();
  }, [provider, reviewId, showToast, state]);
  const submitDecision = (input: DecisionInput) => { setMutation({ status: "loading" }); void provider.submitDecision(input).then((result) => { setMutation(result); if (result.status === "ready") { setState(result); showToast("success", "검토 결과를 저장했습니다."); } else if (result.status === "error") showToast("error", result.error.message); else if (result.status === "not-configured") showToast("error", result.message); }); };
  const performAction = (action: ReviewWorkflowAction, legalOpinion?: string) => { setMutation({ status: "loading" }); void provider.performReviewAction({ reviewId, action, role: workflowRole, legalOpinion }).then((result) => { setMutation(result); if (result.status === "ready") { showToast("success", "검토 처리가 완료되었습니다."); if (action === "delete-review" || action === "complete-legal-approved" || action === "complete-legal-rejected" || action === "complete-legal-needs-revision" || action === "complete-legal-continuable" || action === "close-review") navigate(`/reviews${search}`); else setState(result); } else if (result.status === "error") showToast("error", result.error.message); else if (result.status === "not-configured") showToast("error", result.message); }); };
  const performBackendAction = useCallback(async (action: AllowedAction, legalOpinion?: string, copy?: string) => {
    if (!provider.reviewFlow || state.status !== "ready") return;
    if (action === "PUBLISH" && copy === undefined) {
      setPublishedText("");
      setPublishError("");
      setPublishOpen(true);
      return;
    }
    if (action === "PUBLISH") setPublishError("");
    setBackendPending(true);
    setPendingAction(action);
    try {
      if (action === "DISMISS_SUGGESTION") {
        const suggestionRunId = state.data.suggestion?.runId;
        if (!suggestionRunId) throw new Error("확인할 추천 문구가 없습니다.");
        await provider.reviewFlow.dismissSuggestion(reviewId, suggestionRunId);
        showToast("success", "추천 문구를 닫았습니다.");
        await load();
        return;
      }
      if (action === "START_LEGAL_REVIEW") {
        const submissionId = state.data.legal?.submissionId;
        if (!submissionId) throw new Error("법무 검토 요청을 찾을 수 없습니다.");
        await provider.reviewFlow.startLegalReview(submissionId);
        showToast("success", "법무 검토를 시작했습니다.");
        await load();
        return;
      }
      if (action === "SEND_OPINION") {
        const submissionId = state.data.legal?.submissionId;
        if (!submissionId || !legalOpinion?.trim()) throw new Error("법무 검토 의견을 입력해 주세요.");
        await provider.reviewFlow.sendLegalOpinion(submissionId, legalOpinion.trim());
        showToast("success", "법무 검토 의견을 전송했습니다.");
        await load();
        return;
      }
      if (action === "CANCEL" || action === "PUBLISH") {
        if (action === "PUBLISH") await provider.reviewFlow.closeReview(reviewId, "PUBLISHED", undefined, copy);
        else await provider.reviewFlow.closeReview(reviewId, "CANCELED");
        showToast("success", action === "CANCEL" ? "심의를 취소했습니다." : "게시 및 완료 처리했습니다.");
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
      if (action === "RECHECK_SUGGESTION" || action === "RETRY_RUN") {
        // 재심의·다시 검토는 첫 심의처럼 실시간 추론 경로 화면으로 보낸다.
        if (action === "RECHECK_SUGGESTION") setSuggestionOpen(false);
        navigate(withRouteContext(`/checks/${encodeURIComponent(reviewId)}`, search), { state: { reviewNoticePending: true } });
        return;
      }
      await refreshAfterRun(accepted.runId, action);
    } catch (error) {
      if (action === "PUBLISH") {
        setPublishError(toApiError(error).message);
        return;
      }
      const message = error instanceof Error ? error.message : "검토 작업을 처리하지 못했습니다.";
      showToast("error", action === "RUN_RA" ? `추천 문구 생성 중 문제가 발생했습니다. 다시 시도해 주세요. ${message}` : message);
    } finally {
      setBackendPending(false);
      setPendingAction(null);
    }
  }, [load, navigate, provider, refreshAfterRun, reviewId, search, showToast, state]);
  const detailSearch = () => { const params = new URLSearchParams(search); params.delete("edit"); const query = params.toString(); return query ? `?${query}` : ""; };
  const saveEdit = (input: ReviewUpdateInput) => { setEditMutation({ status: "loading" }); void provider.updateReview(reviewId, input).then((result) => { setEditMutation(result); if (result.status === "ready") { showToast("success", "보고서 정보가 저장되었습니다."); navigate(`/reviews/${reviewId}${detailSearch()}`, { replace: true }); void provider.getReviewDetail(reviewId).then(setState); } else if (result.status === "error") showToast("error", result.error.message); else if (result.status === "not-configured") showToast("error", result.message); }); };
  const marketingReport = provider.reviewFlow && workflowRole === "marketing" && state.status === "ready" && state.data.backendReport;
  const marketingActions = marketingReport && state.status === "ready" ? (() => {
    const detail = state.data;
    const canceled = detail.closeType === "CANCELED";
    const unsuitable = detail.backendReport?.decision === "UNSUITABLE";
    const canCancel = detail.allowedActions?.includes("CANCEL") ?? false;
    const canRecommend = detail.allowedActions?.includes("RUN_RA") ?? false;
    const hasHistory = (detail.suggestionHistory?.length ?? 0) > 0;
    const canRecheck = detail.allowedActions?.includes("RECHECK_SUGGESTION") ?? false;
    // 12/29: 작성자인지는 로그인한 사람과 작성자 id로 판단한다. 예전에는 추천 기록이 있으면 안내가 사라지고 버튼만 잠겨 이유를 알 수 없었다
    // id를 모를 때(가짜 데이터 등)만 예전 방식으로 추정한다
    const otherAuthor = unsuitable && !canceled && !canRecommend && !canCancel && (me && detail.ownerId
      ? me !== detail.ownerId
      : !detail.legal && !detail.suggestion && !hasHistory && detail.runStatus === "SUCCEEDED");
    const published = detail.closeType === "PUBLISHED";
    const chatReview = unsuitable && !canceled && !published ? toSuggestionChatReview(detail) : null;
    const canPublish = detail.allowedActions?.includes("PUBLISH") ?? false;
    const opinionArrived = detail.legal?.legalStatus === "OPINION_SENT";
    // 시안: 부적합이면 [심의 취소]·[AI 추천 요청]을 늘 보여 주고(권한 없으면 잠금), 법무 의견 도착 뒤에는 허용된 버튼만 보여 준다
    const showCancel = !canceled && !published && !detail.suggestion && (unsuitable || canCancel);
    const showRecommend = !canceled && !published && (unsuitable || canRecommend);
    const chatAvailable = canRecommend || canRecheck || hasHistory || chatStatus.running;
    return <>
      <div className="marketing-report-footer">
        <div className="note"><Icon name="info" size={16} /><span role="status">{canceled ? "취소한 심의입니다. 다시 진행할 수 없고, 검토함에 '취소됨'으로 남습니다."
          : published ? "게시 완료한 보고서입니다. 검토함에 '게시 완료'로 남습니다."
          : otherAuthor ? "다른 담당자가 작성한 보고서입니다. AI 추천 요청, 심의 취소는 작성자만 할 수 있습니다."
          : chatStatus.running ? "추천 문구를 생성하고 있습니다. 창을 닫아도 계속 진행됩니다."
          : detail.suggestion || chatStatus.hasSuggestion ? "추천 문구를 확인한 뒤 재심의할 수 있습니다."
          : opinionArrived ? "법무팀 검토 의견을 확인한 뒤 게시할지, 후속 조치를 할지 골라 주세요. AI 추천을 요청하면 추천 문구를 확인한 뒤 재심의할 수 있습니다."
          : unsuitable ? "[AI 추천 요청]을 누르면 추천 문구를 보여 드립니다. 확인 후 재심의할 수 있습니다."
          : "적합 보고서가 법무팀 검토함에 자동 접수되었습니다."}</span></div>
        <div className="actions actions--spread">
          <Button variant="secondary" className="dashboard-open report-back" onClick={() => navigate(`/reviews${search}`)} disabled={backendPending}><Icon name="chevronLeft" size={14} />이전</Button>
          <div className="actions__group">
            {showCancel ? <Button variant="secondary" className="button--cancel" onClick={() => setCancelOpen(true)} disabled={!canCancel || backendPending}>심의 취소</Button> : null}
            {canPublish ? <Button variant="secondary" className="button--publish" onClick={() => void performBackendAction("PUBLISH")} disabled={backendPending}>{pendingAction === "PUBLISH" ? "게시 처리 중..." : "게시 완료"}</Button> : null}
            {showRecommend && chatReview ? <Button onClick={() => setSuggestionOpen(true)} disabled={!chatAvailable || backendPending}>{chatStatus.running ? "진행 과정 보기" : hasHistory || chatStatus.hasSuggestion ? "AI 추천 문구 보기" : "AI 추천 요청"}</Button> : null}
            {detail.allowedActions?.includes("RETRY_RUN") ? <Button onClick={() => void performBackendAction("RETRY_RUN")} disabled={backendPending}>{pendingAction === "RETRY_RUN" ? "다시 검토 중..." : "다시 검토"}</Button> : null}
          </div>
        </div>
        {otherAuthor ? <small>작성자({detail.author})만 할 수 있습니다.</small> : null}
      </div>
      <Dialog open={cancelOpen} title="심의를 취소하시겠습니까?" description="취소한 심의는 검토함에 '취소됨'으로 남고, 다시 진행할 수 없습니다." onClose={() => { if (!backendPending) setCancelOpen(false); }}>
        <p className="marketing-dialog-summary"><span>{detail.title}</span><b>{decisionLabel(detail.backendReport?.decision)}</b></p>
        <div className="actions"><Button variant="secondary" onClick={() => setCancelOpen(false)} disabled={backendPending}>닫기</Button><Button variant="danger" onClick={() => void performBackendAction("CANCEL")} disabled={backendPending}>{pendingAction === "CANCEL" ? "심의 취소 중..." : "심의 취소"}</Button></div>
      </Dialog>
      <Dialog open={publishOpen && canPublish} title="게시 문구 확인" description="실제로 게시할 광고 문구를 붙여 넣어 승인본과 비교해 주세요." onClose={() => { if (!backendPending) setPublishOpen(false); }}>
        <label htmlFor="published-copy">실제 게시 문구</label>
        <textarea id="published-copy" rows={5} value={publishedText} onChange={(event) => { setPublishedText(event.target.value); setPublishError(""); }} disabled={backendPending} />
        {publishError ? <p role="alert">{publishError}</p> : null}
        <div className="actions"><Button variant="secondary" onClick={() => setPublishOpen(false)} disabled={backendPending}>닫기</Button><Button onClick={() => void performBackendAction("PUBLISH", undefined, publishedText)} disabled={backendPending || !publishedText.trim()}>문구 확인 및 게시 완료</Button></div>
      </Dialog>
      {chatReview ? <SuggestionChatDialog key={`${reviewId}-${chatReview.version}`} open={suggestionOpen} review={chatReview} api={chatApi}
        history={toRestoredTurns(detail.suggestionHistory ?? [], detail.additionalProductInfo ?? {})}
        onClose={closeChat} onStatusChange={setChatStatus} onResult={refreshSilently}
        onRecheck={async ({ text, runId }) => {
          if (!provider.reviewFlow) throw new Error("재심의를 요청할 수 없습니다.");
          await provider.reviewFlow.recheckSuggestion(reviewId, runId, undefined, text);
          setSuggestionOpen(false);
          // 재심의는 첫 심의처럼 실시간 추론 경로 화면으로 보낸다
          navigate(withRouteContext(`/checks/${encodeURIComponent(reviewId)}`, search), { state: { reviewNoticePending: true } });
        }} /> : null}
    </>;
  })() : null;
  return <div className={provider.reviewFlow ? "page-stack ai-report-page" : "page-stack"}><PageHeader title="AI 심의 보고서" description="광고 문구의 판단 결과와 근거를 확인합니다." back={{ label: "검토함으로", href: `/reviews${search}`, onClick: () => navigate(`/reviews${search}`) }} actions={<>{state.status === "ready" ? <PdfAction pdfUrl={provider.reviewFlow ? null : state.data.pdfUrl} download={provider.reviewFlow && state.data.report ? () => provider.reviewFlow!.downloadReport(reviewId, workflowRole === "legal" ? state.data.legal?.submissionId : undefined) : undefined} filename={reportFilename(state.data.title, state.data.backendReport?.version, workflowRole === "legal")} /> : null}</>} />{state.status !== "ready" ? <StateView state={state} onRetry={load} /> : (() => {
    const actions = marketingActions ?? (state.data.canDecide && (provider.reviewFlow || state.data.report) ? <ReviewWorkflowActions reviewId={reviewId} status={state.data.status} judgment={state.data.judgment} role={workflowRole} allowedActions={state.data.allowedActions} onAllowedAction={performBackendAction} onAction={performAction} onClose={() => navigate(`/reviews${search}`)} pending={backendPending || mutation?.status === "loading"} /> : <ReviewDecisionForm detail={state.data} onSubmit={submitDecision} pending={mutation?.status === "loading"} />);
    const editForm = editMode ? <ReviewEditForm detail={state.data} pending={editMutation?.status === "loading"} onSave={saveEdit} onCancel={() => navigate(`/reviews/${reviewId}${detailSearch()}`, { replace: true })} /> : null;
    if (provider.reviewFlow && state.data.backendReport) return <>{editForm}<ReportWithVersions report={state.data.backendReport} meta={{ title: state.data.title, category: state.data.category, author: state.data.author }} reviewFlow={provider.reviewFlow} loadVersions={loadVersions} footer={actions}
      sheet={<BackendReportSheet detail={state.data} reviewFlow={provider.reviewFlow} library={provider.library ?? undefined} workflowRole={workflowRole} footer={null} />} /></>;
    return <>{editForm}<Card><h2>{state.data.title}</h2><p className="report-copy">{state.data.copy}</p></Card><ReviewAttachments detail={state.data} reviewFlow={provider.reviewFlow} />{!provider.reviewFlow ? <ReportMeta detail={state.data} /> : null}{state.data.report ? <ReviewReportTabs provider={provider} reviewId={reviewId} stages={reportStagesForStatus(state.data.status, state.data.report)} activeReport={state.data.report} /> : null}<ReviewEvidencePanel detail={state.data} failureMessage={runError && runError.runId === failedRunId ? runError.message : null} />{workflowRole === "marketing" && state.data.legalOpinion ? <Card><h2>법무 검토 의견</h2><p className="report-copy">{state.data.legalOpinion}</p></Card> : null}{actions}</>;
  })()}</div>;
}
