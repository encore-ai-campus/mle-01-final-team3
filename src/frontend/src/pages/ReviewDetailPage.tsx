import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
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
import { ReviewAttachments } from "../components/domain/ReviewAttachments";
import { ReviewReportTabs } from "../components/domain/ReviewReportTabs";
import { ReviewEditForm } from "../components/domain/ReviewEditForm";
import { ReviewWorkflowActions } from "../components/domain/ReviewWorkflowActions";
import { Dialog } from "../components/ui/Dialog";
import { useReviewToast } from "../components/ui/reviewToastContext";
import { reportStagesForStatus } from "../components/domain/reviewStageNavigationData";
import { Badge } from "../components/ui/Badge";
import { EvidenceCard } from "../components/domain/EvidenceCard";
import { Icon } from "../components/ui/Icon";

const categoryLabel: Record<string, string> = {
  GENERAL_FOOD: "일반식품",
  HEALTH_FUNCTIONAL_FOOD: "건강기능식품",
  CHILDREN_PREFERRED_FOOD: "어린이기호식품",
};

const legalStatusLabel = { PENDING: "검토 대기", IN_REVIEW: "검토 중", OPINION_SENT: "의견 도착" } as const;
const decisionLabel = (decision?: string | null) => decision === "SUITABLE" ? "적합" : decision === "UNSUITABLE" ? "부적합" : "";
/** 2026-12-11T… → 2026.12.11 (시안 날짜 형식) */
const dotDate = (value?: string | null) => value ? value.slice(0, 10).replace(/-/g, ".") : "";

/** 실제 API 보고서를 카드 한 장(머리글 → 문구 → 요약 → 근거 → 이전 문구·법무 의견 → 하단 버튼)으로 보여준다. */
function BackendReportSheet({ detail, reviewFlow, workflowRole, footer }: { detail: ReviewDetail; reviewFlow?: DataProvider["reviewFlow"]; workflowRole: ReviewWorkflowRole; footer: ReactNode }) {
  const report = detail.backendReport;
  if (!report) return null;
  const previous = detail.previousBackendReport;
  const findings = detail.findings ?? [];
  const suitable = report.decision === "SUITABLE";
  const legalStatus = detail.legal?.legalStatus;
  // 법무팀이 검토 의견을 보낸 뒤(검토 완료)에만 "법무팀 검토 의견" 구역을 보여 준다
  const opinionSent = legalStatus === "OPINION_SENT";
  return <article className="card ai-report-sheet" aria-label="AI 심의 보고서">
    <header className="ai-report-sheet__header">
      <div>
        <div className="ai-report-chips"><span className="ai-report-chip">{report.version}차 심의{report.stage === "RA_RECHECK" ? " · 추천 문구" : ""}</span>{detail.closeType === "CANCELED" ? <span className="ai-report-chip ai-report-chip--muted">취소됨 · {dotDate(detail.processedAt)}</span> : detail.closeType === "PUBLISHED" ? <span className="ai-report-chip ai-report-chip--published">게시 완료 · {dotDate(detail.processedAt)}</span> : null}</div>
        <h2>{detail.title}</h2>
        <p className="ai-report-meta">
          <span>{categoryLabel[detail.category] ?? detail.category}</span><span aria-hidden="true">·</span><span>작성자 {detail.author}</span><span aria-hidden="true">·</span><span>작성일 {dotDate(detail.submittedAt)}</span>
          {detail.recognitionNo ? <><span aria-hidden="true">·</span><span>인정번호 {detail.recognitionNo}</span></> : null}
          <span aria-hidden="true">·</span><span>자동 저장 완료</span>
          {report.version > 1 ? <><span aria-hidden="true">·</span><span className="ai-report-chip ai-report-chip--version">v{report.version}</span></> : null}
          {detail.legal?.legalStatus === "OPINION_SENT" ? <><span aria-hidden="true">·</span><span className="ai-report-chip ai-report-chip--arrived">검토 의견 도착 · {dotDate(detail.legal.decidedAt)}</span></> : null}
        </p>
      </div>
      <div className={suitable ? "ai-report-verdict ai-report-verdict--suitable" : "ai-report-verdict ai-report-verdict--unsuitable"}><span>판정 결과</span><strong>{suitable ? "적합" : "부적합"}</strong></div>
    </header>
    <section className="ai-report-sheet__section"><h3>검토한 광고 문구</h3><p className="ai-report-copybox report-copy">{report.reviewedText}</p></section>
    <section className="ai-report-sheet__section ai-report-sheet__section--summary"><h3>검토 요약</h3><p>{report.summary || "요약이 없습니다."}</p></section>
    <section className="ai-report-sheet__section"><h3>판단 근거 및 개선 의견</h3>
      {report.improvementNote ? <p>{report.improvementNote}</p> : null}
      {findings.length > 0 ? <div className="review-evidence__list">{findings.map((finding) => <article className="review-evidence__item" key={finding.id}><div className="finding-card__header"><Badge tone={finding.severity === "violation-suspected" ? "danger" : finding.severity === "ambiguous" ? "warning" : "success"}>{finding.severity === "violation-suspected" ? "위반 의심" : finding.severity === "ambiguous" ? "애매" : "안전"}</Badge><strong>{finding.phrase}</strong></div><p>{finding.reason}</p><EvidenceCard finding={finding} /></article>)}</div>
        : !report.improvementNote ? <p className="ai-report-muted">연결된 AI 근거가 없습니다. 원문과 담당자 검토 기준을 확인해 주세요.</p> : null}
    </section>
    {detail.attachments.length > 0 ? <section className="ai-report-sheet__section ai-report-sheet__attachments"><ReviewAttachments detail={detail} reviewFlow={reviewFlow} /></section> : null}
    {previous || opinionSent ? <section className="ai-report-sheet__section" aria-label="이전 문구와 법무 의견">
      {previous ? <><h3>이전 문구 (v{previous.version} · {previous.version}차 {decisionLabel(previous.decision)})</h3><p className="ai-report-copybox ai-report-copybox--previous report-copy">{previous.reviewedText}</p></> : null}
      {opinionSent ? <div className="ai-report-legal"><h3 className="ai-report-legal__label"><span>법무팀 검토 의견</span><span className="ai-report-status ai-report-status--arrived">{legalStatusLabel.OPINION_SENT}</span></h3>{detail.legalOpinion && workflowRole !== "legal" ? <p className="ai-report-copybox ai-report-copybox--opinion report-copy">{detail.legalOpinion}</p> : null}</div> : null}
    </section> : null}
    {footer ? <div className="ai-report-sheet__footer">{footer}</div> : null}
  </article>;
}

export function ReviewDetailPage({ provider, workflowRole = "unknown" }: { provider: DataProvider; workflowRole?: ReviewWorkflowRole }) {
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
  const [suggestionOpen, setSuggestionOpen] = useState(false);
  const startRequested = useRef(false);
  const load = useCallback(() => { setState({ status: "loading" }); void provider.getReviewDetail(reviewId).then(setState); }, [provider, reviewId]);
  useEffect(() => { load(); }, [load]);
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
  const performBackendAction = useCallback(async (action: AllowedAction, legalOpinion?: string) => {
    if (!provider.reviewFlow || state.status !== "ready") return;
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
        await provider.reviewFlow.closeReview(reviewId, action === "PUBLISH" ? "PUBLISHED" : "CANCELED");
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
      if (action === "RECHECK_SUGGESTION") setSuggestionOpen(false);
      await refreshAfterRun(accepted.runId, action);
    } catch (error) {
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
    const otherAuthor = unsuitable && !canceled && !detail.legal && !detail.suggestion && !canCancel && !canRecommend && detail.runStatus === "SUCCEEDED";
    const published = detail.closeType === "PUBLISHED";
    const canPublish = detail.allowedActions?.includes("PUBLISH") ?? false;
    const opinionArrived = detail.legal?.legalStatus === "OPINION_SENT";
    // 시안: 부적합이면 [심의 취소]·[AI 추천 요청]을 늘 보여 주고(권한 없으면 잠금), 법무 의견 도착 뒤에는 허용된 버튼만 보여 준다
    const showCancel = !canceled && !published && !detail.suggestion && (unsuitable || canCancel);
    const showRecommend = !canceled && !published && !detail.suggestion && (unsuitable || canRecommend);
    return <>
      <div className="marketing-report-footer">
        <div className="note"><Icon name="info" size={16} /><span role="status">{canceled ? "취소한 심의입니다. 다시 진행할 수 없고, 검토함에 '취소됨'으로 남습니다."
          : published ? "게시 완료한 보고서입니다. 검토함에 '게시 완료'로 남습니다."
          : otherAuthor ? "다른 담당자가 작성한 보고서입니다. AI 추천 요청, 심의 취소는 작성자만 할 수 있습니다."
          : detail.suggestion ? "추천 문구를 확인한 뒤 재심의할 수 있습니다."
          : pendingAction === "RUN_RA" ? "추천 문구를 생성하고 있습니다. 잠시만 기다려 주세요."
          : opinionArrived ? "법무팀 검토 의견을 확인한 뒤 게시할지, 후속 조치를 할지 골라 주세요. AI 추천을 요청하면 추천 문구를 확인한 뒤 재심의할 수 있습니다."
          : unsuitable ? "[AI 추천 요청]을 누르면 추천 문구를 보여 드립니다. 확인 후 재심의할 수 있습니다."
          : "적합 보고서가 법무팀 검토함에 자동 접수되었습니다."}</span></div>
        <div className="actions actions--spread">
          <Button variant="secondary" onClick={() => navigate(`/reviews${search}`)} disabled={backendPending}><Icon name="chevronLeft" size={14} />이전</Button>
          <div className="actions__group">
            {showCancel ? <Button variant="secondary" className="button--cancel" onClick={() => setCancelOpen(true)} disabled={!canCancel || backendPending}>심의 취소</Button> : null}
            {canPublish ? <Button variant="secondary" className="button--publish" onClick={() => void performBackendAction("PUBLISH")} disabled={backendPending}>{pendingAction === "PUBLISH" ? "게시 처리 중..." : "게시 완료"}</Button> : null}
            {showRecommend ? <Button onClick={() => void performBackendAction("RUN_RA")} disabled={!canRecommend || backendPending}>{pendingAction === "RUN_RA" ? "추천 문구 생성 중..." : "AI 추천 요청"}</Button> : null}
            {detail.suggestion && detail.allowedActions?.includes("RECHECK_SUGGESTION") ? <Button onClick={() => setSuggestionOpen(true)} disabled={backendPending}>AI 추천 문구 보기</Button> : null}
            {detail.allowedActions?.includes("RETRY_RUN") ? <Button onClick={() => void performBackendAction("RETRY_RUN")} disabled={backendPending}>{pendingAction === "RETRY_RUN" ? "다시 검토 중..." : "다시 검토"}</Button> : null}
          </div>
        </div>
        {otherAuthor ? <small>작성자({detail.author})만 할 수 있습니다.</small> : null}
      </div>
      <Dialog open={cancelOpen} title="심의를 취소하시겠습니까?" description="취소한 심의는 검토함에 '취소됨'으로 남고, 다시 진행할 수 없습니다." onClose={() => { if (!backendPending) setCancelOpen(false); }}>
        <p className="marketing-dialog-summary"><span>{detail.title}</span><b>{decisionLabel(detail.backendReport?.decision)}</b></p>
        <div className="actions"><Button variant="secondary" onClick={() => setCancelOpen(false)} disabled={backendPending}>닫기</Button><Button variant="danger" onClick={() => void performBackendAction("CANCEL")} disabled={backendPending}>{pendingAction === "CANCEL" ? "심의 취소 중..." : "심의 취소"}</Button></div>
      </Dialog>
      <Dialog open={suggestionOpen && !!detail.suggestion} title="AI 추천 문구" description="부적합 사유를 반영해 만든 문구입니다." onClose={() => { if (!backendPending) setSuggestionOpen(false); }}>
        <p className="marketing-dialog-summary"><span>{detail.title}</span><b className="marketing-dialog-summary__bad">{decisionLabel(detail.backendReport?.decision)}</b></p><div className="field recommendation-dialog__field"><span>추천 문구</span><p className="recommendation-dialog__copy">{detail.suggestion?.text}</p></div><p className="recommendation-dialog__ask">이 문구로 재심의하시겠습니까?</p>
        <div className="actions"><Button variant="secondary" onClick={() => setSuggestionOpen(false)} disabled={backendPending}>닫기</Button><Button onClick={() => void performBackendAction("RECHECK_SUGGESTION")} disabled={backendPending || !detail.allowedActions?.includes("RECHECK_SUGGESTION")}>{pendingAction === "RECHECK_SUGGESTION" ? "재심의 중..." : "재심의"}</Button></div>
      </Dialog>
    </>;
  })() : null;
  return <div className={provider.reviewFlow ? "page-stack ai-report-page" : "page-stack"}><PageHeader title="AI 심의 보고서" description="광고 문구의 판단 결과와 근거를 확인합니다." back={{ label: "검토함으로", href: `/reviews${search}`, onClick: () => navigate(`/reviews${search}`) }} actions={<>{state.status === "ready" ? <PdfAction pdfUrl={provider.reviewFlow ? null : state.data.pdfUrl} download={provider.reviewFlow && state.data.report ? () => provider.reviewFlow!.downloadReport(reviewId, workflowRole === "legal" ? state.data.legal?.submissionId : undefined) : undefined} filename={`review-report-${reviewId}.pdf`} /> : null}</>} />{state.status !== "ready" ? <StateView state={state} onRetry={load} /> : (() => {
    const actions = marketingActions ?? (state.data.canDecide && (provider.reviewFlow || state.data.report) ? <ReviewWorkflowActions reviewId={reviewId} status={state.data.status} judgment={state.data.judgment} role={workflowRole} allowedActions={state.data.allowedActions} onAllowedAction={performBackendAction} onAction={performAction} onClose={() => navigate(`/reviews${search}`)} pending={backendPending || mutation?.status === "loading"} /> : <ReviewDecisionForm detail={state.data} onSubmit={submitDecision} pending={mutation?.status === "loading"} />);
    const editForm = editMode ? <ReviewEditForm detail={state.data} pending={editMutation?.status === "loading"} onSave={saveEdit} onCancel={() => navigate(`/reviews/${reviewId}${detailSearch()}`, { replace: true })} /> : null;
    if (provider.reviewFlow && state.data.backendReport) return <>{editForm}<BackendReportSheet detail={state.data} reviewFlow={provider.reviewFlow} workflowRole={workflowRole} footer={actions} /></>;
    return <>{editForm}<Card><h2>{state.data.title}</h2><p className="report-copy">{state.data.copy}</p></Card><ReviewAttachments detail={state.data} reviewFlow={provider.reviewFlow} />{!provider.reviewFlow ? <ReportMeta detail={state.data} /> : null}{state.data.report ? <ReviewReportTabs provider={provider} reviewId={reviewId} stages={reportStagesForStatus(state.data.status, state.data.report)} activeReport={state.data.report} /> : null}<ReviewEvidencePanel detail={state.data} />{workflowRole === "marketing" && state.data.legalOpinion ? <Card><h2>법무 검토 의견</h2><p className="report-copy">{state.data.legalOpinion}</p></Card> : null}{actions}</>;
  })()}</div>;
}
