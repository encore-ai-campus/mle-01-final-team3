import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import type { DataProvider } from "../types/api";
import type { LegalSubmissionDetail, RuleCheckResult } from "../api/reviewFlowTypes";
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
import { LawOriginalDialog } from "../components/domain/LawOriginalDialog";
import { ReportWithVersions } from "../components/domain/ReportWithVersions";
import { dotDateTime, reportFilename } from "../components/domain/reportFormat";
import { InferenceTrace } from "../components/domain/InferenceTrace";
import { RuleCheckBox } from "../components/domain/RuleCheckBox";
import { RuleRegister } from "../components/domain/RuleRegister";
import { ruleOpinion } from "../components/domain/ruleOpinion";

export function LegalReviewDetail({ provider, submissionId }: { provider: DataProvider; submissionId: string }) {
  const navigate = useNavigate();
  const { showToast } = useReviewToast();
  const [state, setState] = useState<DataState<LegalSubmissionDetail>>({ status: "loading" });
  const [revision, setRevision] = useState(0);
  const [opinion, setOpinion] = useState("");
  const [evidence, setEvidence] = useState<Record<string, string>>({}); // 확인할 말 → 확인한 증빙
  const [filledBy, setFilledBy] = useState<string | null>(null); // 의견란을 채운 사내 규칙 번호
  const opinionRef = useRef<HTMLTextAreaElement>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [lawId, setLawId] = useState<string | null>(null);
  const closeLaw = useCallback(() => setLawId(null), []);
  const autoStartAttempted = useRef<string | null>(null);
  const load = useCallback(() => setRevision((value) => value + 1), []);
  const loadVersions = useCallback(() => provider.reviewFlow ? provider.reviewFlow.getSubmissionVersions(submissionId) : Promise.reject(new Error("버전 이력을 조회할 수 없습니다.")), [provider.reviewFlow, submissionId]);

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
    if (!provider.reviewFlow || !opinion.trim() || state.status !== "ready") return;
    const checked = (state.data.factEvidence?.items ?? []).flatMap((item) => evidence[item.text]?.trim() ? [{ text: item.text, evidence: evidence[item.text].trim() }] : []);
    setPending(true);
    try {
      await (checked.length ? provider.reviewFlow.sendLegalOpinion(submissionId, opinion.trim(), undefined, checked) : provider.reviewFlow.sendLegalOpinion(submissionId, opinion.trim()));
      setConfirmOpen(false);
      setOpinion("");
      setEvidence({});
      setFilledBy(null);
      showToast("success", "법무 검토 의견을 전송했습니다.");
      load();
    } catch (reason) {
      setConfirmOpen(false);
      showToast("error", reason instanceof Error ? reason.message : "검토 의견 전송에 실패했습니다. 다시 시도해 주세요.");
    } finally { setPending(false); }
  };

  const recheckRules = async () => {
    if (!provider.reviewFlow) return;
    try {
      const ruleCheck = await provider.reviewFlow.recheckRules(submissionId);
      setState((current) => current.status === "ready" && current.data.submissionId === submissionId ? { status: "ready", data: { ...current.data, ruleCheck } } : current);
      if (ruleCheck.status === "FAILED") showToast("error", "사내 규칙과 대조하지 못했습니다. 잠시 후 다시 시도해 주세요.");
    } catch (reason) {
      showToast("error", reason instanceof Error ? reason.message : "사내 규칙과 대조하지 못했습니다.");
    }
  };

  /** 쓰던 의견이 있으면 지우지 않고 아래에 이어 붙인다 */
  const writeFromRule = (result: RuleCheckResult) => {
    const next = [opinion.trim(), ruleOpinion(result)].filter(Boolean).join("\n\n");
    if (next.length > OPINION_MAX) { showToast("error", `의견은 ${OPINION_MAX.toLocaleString()}자까지 쓸 수 있어 더 채우지 못했습니다.`); return; }
    setOpinion(next);
    setFilledBy(result.code);
    opinionRef.current?.focus();
  };

  const header = (actions?: React.ReactNode) => <PageHeader back={{ label: "검토함으로", href: "/legal-submissions", onClick: () => navigate("/legal-submissions") }} title="검토 보고서" description="마케팅팀이 검토를 요청한 보고서와 AI 판단 근거를 확인하고 검토 의견을 보냅니다." actions={actions} />;
  if (state.status !== "ready") return <div className="page-stack ai-report-page legal-report-page">{header()}<StateView state={state} onRetry={load} /></div>;
  const detail = state.data;
  const mapped = mapLegalSubmissionDetailToDomain(detail);
  const canSend = detail.allowedActions.includes("SEND_OPINION");
  const sent = detail.legalStatus === "OPINION_SENT";
  const hierarchies = (mapped.findings ?? []).flatMap((finding) => finding.evidence.flatMap((item) => item.hierarchy ? [item.hierarchy] : []));
  const hint = <p className="opinion-panel__hint">의견은 마케팅 담당자에게 전달되며, 최종 판단은 마케팅 담당자가 합니다.</p>;
  const facts = detail.factEvidence?.items ?? [];
  const unproved = facts.filter((item) => (evidence[item.text]?.trim().length ?? 0) < 2).length;
  const factPanel = facts.length ? <div className="opinion-panel__facts">
    <h3>증빙 확인</h3>
    <p className="opinion-panel__hint">{sent
      ? detail.factEvidence?.confirmed ? "모든 내용에 확인 이력이 남아 있습니다. 적은 글은 누가 무엇으로 확인했는지 남기는 기록이며, 증빙의 진위를 확인한 결과가 아닙니다." : "증빙을 모두 확인하지 않아 이 문구는 게시할 수 없습니다."
      : "등록 정보와 일치하지만 확인되지 않은 내용입니다. 증빙을 직접 확인한 뒤 무엇으로 확인했는지 모두 적어야 게시할 수 있습니다. 적은 글은 확인 이력으로 남습니다."}</p>
    {facts.map((item) => <label key={item.text} className="opinion-panel__fact">
      <strong>{item.text}</strong>
      <span className="opinion-panel__hint">등록 정보: {item.registered}</span>
      {sent ? <span>{item.evidence ?? "확인하지 않음"}</span>
        : canSend ? <input aria-label={`${item.text} 증빙`} value={evidence[item.text] ?? ""} maxLength={200} placeholder={`예: ${item.needed}`} onChange={(event) => setEvidence((now) => ({ ...now, [item.text]: event.target.value }))} /> : null}
    </label>)}
  </div> : null;
  const opinionPanel = <section className="card opinion-panel">
    <h2>{sent ? "보낸 의견" : "검토 의견"}</h2>
    {factPanel}
    {sent ? <div className="opinion-panel__body">
      <p className="opinion-panel__sent"><Icon name="check" size={18} strokeWidth={2.2} />의견을 전송했습니다.</p>
      {detail.reason ? <p className="ai-report-copybox ai-report-copybox--opinion report-copy">{detail.reason}</p> : null}
      <p className="opinion-panel__hint">{[detail.reviewer?.name, dotDateTime(detail.decidedAt)].filter(Boolean).join(" · ")}</p>
      {provider.library ? <RuleRegister linked={detail.ruleDraft} /> : null}
    </div> : canSend ? <div className="opinion-panel__body opinion-panel__body--form">
      <textarea ref={opinionRef} aria-label="검토 의견" value={opinion} onChange={(event) => setOpinion(event.target.value)} placeholder="마케팅 담당자에게 전달할 의견을 작성해 주세요." maxLength={OPINION_MAX} />
      {filledBy ? <p role="status" className="opinion-panel__filled">사내 규칙 {filledBy} 내용으로 채웠습니다. 고친 뒤 보내세요.</p> : hint}
      <Button disabled={pending || !opinion.trim()} onClick={() => setConfirmOpen(true)}>의견 전송</Button>
    </div> : detail.legalStatus === "PENDING" ? <div className="opinion-panel__body">
      <p className="opinion-panel__hint">검토를 시작하면 의견을 작성할 수 있습니다.</p>
      <Button variant="secondary" disabled={pending} onClick={() => void start()}>검토 시작</Button>
    </div> : <div className="opinion-panel__body"><p className="opinion-panel__hint">다른 담당자가 검토 중인 보고서입니다. 검토 의견은 담당자만 보낼 수 있습니다.</p></div>}
  </section>;
  const library = provider.library;
  const ruleBox = library && detail.ruleCheck !== undefined ? <RuleCheckBox check={detail.ruleCheck} api={library} submissionId={detail.submissionId} onWrite={canSend ? writeFromRule : undefined} onRecheck={recheckRules} /> : null;
  const marks = detail.ruleCheck?.results.flatMap((result) => result.matches.map((match) => match.text)) ?? [];
  return <div className="page-stack ai-report-page legal-report-page">
    {header(provider.reviewFlow ? <PdfAction pdfUrl={null} download={() => provider.reviewFlow!.downloadReport(detail.reviewId, detail.submissionId)} filename={reportFilename(detail.title, detail.report.version, true)} /> : null)}
    <ReportWithVersions legalView report={detail.report} meta={{ title: detail.title, category: detail.productCategory, author: detail.sender?.name ?? "미지정" }} reviewFlow={provider.reviewFlow} loadVersions={loadVersions} side={opinionPanel}
      sheet={<BackendReportSheet legalView detail={mapped} reviewFlow={provider.reviewFlow} workflowRole="legal" ruleCheck={ruleBox} marks={marks} trace={provider.reviewFlow ? <InferenceTrace reviewFlow={provider.reviewFlow} runId={detail.reportRunId} mode="legal" adCopy={detail.report.reviewedText} hierarchies={hierarchies} finished onOpenLaw={library ? setLawId : undefined} /> : null} footer={null} />} />
    {library ? <LawOriginalDialog api={library} provisionId={lawId} onClose={closeLaw} notFoundText="자료실에 원문이 없는 근거입니다. 현행 법률·시행령·시행규칙·고시의 조문만 볼 수 있습니다." /> : null}
    <Dialog open={confirmOpen} title="검토 의견을 전송할까요?" description="마케팅 담당자에게 바로 전달됩니다. 전송한 의견은 수정할 수 없습니다." onClose={() => { if (!pending) setConfirmOpen(false); }}>
      <p className="ai-report-copybox ai-report-copybox--opinion report-copy">{opinion.trim()}</p>
      {unproved ? <p role="alert" className="opinion-panel__hint">증빙을 적지 않은 내용이 {unproved}건 있습니다. 이대로 보내면 마케팅 담당자는 이 문구를 게시할 수 없습니다.</p> : null}
      <div className="actions"><Button variant="secondary" disabled={pending} onClick={() => setConfirmOpen(false)}>취소</Button><Button disabled={pending} onClick={() => void send()}>{pending ? "전송 중…" : "전송"}</Button></div>
    </Dialog>
  </div>;
}
