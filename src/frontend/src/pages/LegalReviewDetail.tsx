import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import type { DataProvider } from "../types/api";
import type { LegalSubmissionDetail } from "../api/reviewFlowTypes";
import type { DataState } from "../types/domain";
import { OPINION_MAX } from "../utils/inputLimits";
import { mapLegalSubmissionDetailToDomain } from "../api/reviewFlowMappers";
import { PageHeader } from "../components/layout/PageHeader";
import { Button } from "../components/ui/Button";
import { Dialog } from "../components/ui/Dialog";
import { StateView } from "../components/ui/StateView";
import { PdfAction } from "../components/domain/PdfAction";
import { useReviewToast } from "../components/ui/reviewToastContext";
import { BackendReportSheet } from "../components/domain/BackendReportSheet";
import { Icon } from "../components/ui/Icon";
import { InferenceTrace } from "../components/domain/InferenceTrace";


export function LegalReviewDetail({ provider, submissionId }: { provider: DataProvider; submissionId: string }) {
  const navigate = useNavigate();
  const { showToast } = useReviewToast();
  const [state, setState] = useState<DataState<LegalSubmissionDetail>>({ status: "loading" });
  const [revision, setRevision] = useState(0);
  const [opinion, setOpinion] = useState("");
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const autoStartAttempted = useRef<string | null>(null);
  const load = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    if (!provider.reviewFlow) { setState({ status: "not-configured", message: "법무 검토 API가 설정되지 않았습니다." }); return; }
    let active = true;
    setState({ status: "loading" });
    void provider.reviewFlow.getLegalSubmission(submissionId).then((detail) => {
      if (active) setState({ status: "ready", data: detail });
    }).catch((reason: unknown) => {
      if (active) setState({ status: "error", error: { kind: "unknown", message: reason instanceof Error ? reason.message : "보고서를 불러오지 못했습니다." } });
    });
    return () => { active = false; };
  }, [provider, submissionId, revision]);

  const start = useCallback(async () => {
    if (!provider.reviewFlow) return;
    setPending(true);
    try {
      const started = await provider.reviewFlow.startLegalReview(submissionId);
      // 보고서는 그대로이고 상태·담당자·버튼만 바뀌므로, 보고서 전체를 다시 불러오지 않고 받은 값만 바꿔 끼운다
      setState((current) => current.status === "ready" && current.data.submissionId === started.submissionId
        ? { status: "ready", data: { ...current.data, legalStatus: started.legalStatus, reviewer: started.reviewer, startedAt: started.startedAt, allowedActions: started.allowedActions } }
        : current);
      showToast("success", "검토를 시작했습니다.");
    } catch (reason) {
      showToast("error", reason instanceof Error ? reason.message : "검토를 시작하지 못했습니다.");
    } finally { setPending(false); }
  }, [provider, submissionId, showToast]);

  useEffect(() => {
    if (state.status !== "ready" || state.data.legalStatus !== "PENDING" || autoStartAttempted.current === submissionId) return;
    autoStartAttempted.current = submissionId;
    void start();
  }, [state, submissionId, start]);

  const send = async () => {
    if (!provider.reviewFlow || !opinion.trim()) return;
    setPending(true);
    try {
      await provider.reviewFlow.sendLegalOpinion(submissionId, opinion.trim());
      setConfirmOpen(false);
      setOpinion("");
      showToast("success", "법무 검토 의견을 전송했습니다.");
      load();
    } catch (reason) {
      setConfirmOpen(false);
      showToast("error", reason instanceof Error ? reason.message : "검토 의견 전송에 실패했습니다. 다시 시도해 주세요.");
    } finally { setPending(false); }
  };

  const header = (actions?: React.ReactNode) => <PageHeader back={{ label: "검토함으로", href: "/legal-submissions", onClick: () => navigate("/legal-submissions") }} title="검토 보고서" description="마케팅팀이 검토를 요청한 보고서와 AI 판단 근거를 확인하고 검토 의견을 보냅니다." actions={actions} />;
  if (state.status !== "ready") return <div className="page-stack ai-report-page legal-report-page">{header()}<StateView state={state} onRetry={load} /></div>;
  const detail = state.data;
  const mapped = mapLegalSubmissionDetailToDomain(detail);
  const canStart = detail.allowedActions.includes("START_LEGAL_REVIEW");
  const canSend = detail.allowedActions.includes("SEND_OPINION");
  const sent = detail.legalStatus === "OPINION_SENT";
  const hierarchies = (mapped.findings ?? []).flatMap((finding) => finding.evidence.flatMap((item) => item.hierarchy ? [item.hierarchy] : []));
  const versionText = `${detail.report.version}차 ${detail.decision === "SUITABLE" ? "적합" : "부적합"}`;
  const noteText = sent
    ? "검토 의견을 보낸 보고서입니다. 의견은 마케팅팀에 전달되었고, 최종 판단은 마케팅 담당자가 합니다."
    : canSend ? "검토 의견을 작성해 전송해 주세요. 최종 판단은 마케팅 담당자가 합니다."
      : "다른 담당자가 검토 중인 보고서입니다. 검토 의견은 담당자만 보낼 수 있습니다.";
  const footer = <div className="marketing-report-footer">
    <div className="note"><Icon name="info" size={16} />{noteText}</div>
    {canStart || canSend ? <div className="actions">{canStart ? <Button variant="secondary" disabled={pending} onClick={() => void start()}>검토 시작</Button> : null}{canSend ? <Button disabled={pending} onClick={() => setConfirmOpen(true)}>검토 의견 작성</Button> : null}</div> : null}
  </div>;
  return <div className="page-stack ai-report-page legal-report-page">
    {header(provider.reviewFlow ? <PdfAction pdfUrl={null} download={() => provider.reviewFlow!.downloadReport(detail.reviewId, detail.submissionId)} filename={`legal-report-${detail.reviewId}.pdf`} /> : null)}
    <BackendReportSheet legalView detail={mapped} reviewFlow={provider.reviewFlow} workflowRole="legal" trace={provider.reviewFlow ? <InferenceTrace reviewFlow={provider.reviewFlow} runId={detail.reportRunId} mode="legal" adCopy={detail.report.reviewedText} hierarchies={hierarchies} finished /> : null} footer={footer} />
    <Dialog open={confirmOpen} title="검토 의견 작성" description="의견은 마케팅 담당자에게 바로 전달됩니다. 최종 판단은 마케팅 담당자가 합니다." onClose={() => { if (!pending) setConfirmOpen(false); }}>
      <div className="marketing-dialog-summary"><b>{detail.title}</b><span>{versionText}</span></div>
      <div className="field"><div className="field__label-row"><label htmlFor="legal-opinion">검토 의견</label><span className="field__hint">필수</span></div><textarea id="legal-opinion" value={opinion} onChange={(event) => setOpinion(event.target.value)} placeholder="마케팅 담당자에게 전달할 검토 의견을 적어 주세요." rows={5} maxLength={OPINION_MAX} required /></div>
      <div className="actions"><Button variant="secondary" disabled={pending} onClick={() => setConfirmOpen(false)}>취소</Button><Button disabled={pending || !opinion.trim()} onClick={() => void send()}>{pending ? "전송 중…" : "전송"}</Button></div>
    </Dialog>
  </div>;
}
