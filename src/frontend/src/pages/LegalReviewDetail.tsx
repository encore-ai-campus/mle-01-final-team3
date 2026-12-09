import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import type { DataProvider } from "../types/api";
import type { LegalSubmissionDetail } from "../api/reviewFlowTypes";
import type { DataState } from "../types/domain";
import { mapLegalSubmissionDetailToDomain } from "../api/reviewFlowMappers";
import { PageHeader } from "../components/layout/PageHeader";
import { Card } from "../components/ui/Card";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Dialog } from "../components/ui/Dialog";
import { StateView } from "../components/ui/StateView";
import { ReviewAttachments } from "../components/domain/ReviewAttachments";
import { ReviewEvidencePanel } from "../components/domain/ReviewEvidencePanel";
import { PdfAction } from "../components/domain/PdfAction";
import { useReviewToast } from "../components/ui/reviewToastContext";

const legalStatusText = { PENDING: "검토 대기", IN_REVIEW: "검토 중", OPINION_SENT: "검토 의견 전송" } as const;
const categoryText = { GENERAL_FOOD: "일반식품", HEALTH_FUNCTIONAL_FOOD: "건강기능식품", CHILDREN_PREFERRED_FOOD: "어린이 기호식품" } as const;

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
      await provider.reviewFlow.startLegalReview(submissionId);
      showToast("success", "검토를 시작했습니다.");
      load();
    } catch (reason) {
      showToast("error", reason instanceof Error ? reason.message : "검토를 시작하지 못했습니다.");
    } finally { setPending(false); }
  }, [provider, submissionId, load, showToast]);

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

  if (state.status !== "ready") return <div className="page-stack"><PageHeader title="검토 보고서" description="마케팅팀이 전송한 보고서와 AI 판단 근거를 확인합니다." /><StateView state={state} onRetry={load} /></div>;
  const detail = state.data;
  const mapped = mapLegalSubmissionDetailToDomain(detail);
  const canStart = detail.allowedActions.includes("START_LEGAL_REVIEW");
  const canSend = detail.allowedActions.includes("SEND_OPINION");
  return <div className="page-stack legal-report-page">
    <PageHeader title="검토 보고서" description="마케팅팀이 전송한 보고서와 AI 판단 근거를 확인합니다." actions={<><Link className="button button--secondary" to="/legal-submissions">목록으로</Link>{provider.reviewFlow ? <PdfAction pdfUrl={null} download={() => provider.reviewFlow!.downloadReport(detail.reviewId, detail.submissionId)} filename={`legal-report-${detail.reviewId}.pdf`} /> : null}</>} />
    <Card className="legal-report-summary">
      <div className="legal-report-summary__heading"><div><p className="section-eyebrow">REPORT</p><h2>{detail.title}</h2></div><Badge tone={detail.legalStatus === "OPINION_SENT" ? "success" : "info"}>{legalStatusText[detail.legalStatus]}</Badge></div>
      <dl className="legal-report-meta"><div><dt>종류</dt><dd>{categoryText[detail.productCategory]}</dd></div><div><dt>작성자</dt><dd>{detail.sender?.name ?? "—"}</dd></div><div><dt>작성일</dt><dd>{detail.sentAt.slice(0, 10)}</dd></div><div><dt>접수일</dt><dd>{detail.sentAt.slice(0, 10)}</dd></div><div><dt>담당자</dt><dd>{detail.reviewer?.name ?? "미지정"}</dd></div><div><dt>처리일</dt><dd>{detail.decidedAt?.slice(0, 10) ?? "—"}</dd></div></dl>
      <div className={detail.decision === "SUITABLE" ? "legal-ai-verdict legal-ai-verdict--suitable" : "legal-ai-verdict legal-ai-verdict--unsuitable"}><span>AI 판정</span><strong>{detail.decision === "SUITABLE" ? "적합" : "부적합"}</strong></div>
    </Card>
    <Card><h2>검토한 광고 문구</h2><p className="report-copy">{detail.text}</p></Card>
    {detail.previousReport ? <Card className="legal-previous-copy"><h2>이전 문구 (v{detail.previousReport.version})</h2><p className="report-copy">{detail.previousReport.reviewedText}</p></Card> : null}
    <Card><h2>AI 검토 요약</h2><p>{detail.report.summary || "요약이 없습니다."}</p>{detail.report.improvementNote ? <p className="field__hint">개선 안내: {detail.report.improvementNote}</p> : null}</Card>
    <ReviewAttachments detail={mapped} reviewFlow={provider.reviewFlow} />
    <ReviewEvidencePanel detail={mapped} title="검토 포인트" />
    <Card><h2>검토 의견</h2>{detail.reason ? <p className="report-copy">{detail.reason}</p> : <p>등록된 법무 의견이 없습니다.</p>}
      <div className="legal-report-actions">{canStart ? <Button disabled={pending} onClick={() => void start()}>검토 시작</Button> : null}{canSend ? <Button disabled={pending} onClick={() => setConfirmOpen(true)}>검토 의견 작성</Button> : null}<Button variant="secondary" onClick={() => navigate("/legal-submissions")}>닫기</Button></div>
    </Card>
    <Dialog open={confirmOpen} title="검토 의견 작성" description="법무 검토 의견을 입력해 주세요." onClose={() => { if (!pending) setConfirmOpen(false); }}><label className="field" htmlFor="legal-opinion"><span>검토 의견</span><textarea id="legal-opinion" value={opinion} onChange={(event) => setOpinion(event.target.value)} placeholder="검토 의견을 입력해 주세요." rows={5} required /></label><div className="legal-report-actions"><Button variant="secondary" disabled={pending} onClick={() => setConfirmOpen(false)}>취소</Button><Button disabled={pending || !opinion.trim()} onClick={() => void send()}>{pending ? "전송 중…" : "전송"}</Button></div></Dialog>
  </div>;
}
