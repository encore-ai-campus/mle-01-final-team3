import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import type { DataProvider } from "../types/api";
import { mapLegalSubmissionDetailToDomain } from "../api/reviewFlowMappers";
import type { LegalSubmissionListQuery } from "../api/reviewFlowTypes";
import type { DataState, ReviewDetail } from "../types/domain";
import { PageHeader } from "../components/layout/PageHeader";
import { Card } from "../components/ui/Card";
import { Button } from "../components/ui/Button";
import { StateView } from "../components/ui/StateView";
import { ReviewEvidencePanel } from "../components/domain/ReviewEvidencePanel";
import { ReviewAttachments } from "../components/domain/ReviewAttachments";
import { ReviewWorkflowActions } from "../components/domain/ReviewWorkflowActions";
import { PdfAction } from "../components/domain/PdfAction";

export function LegalSubmissionsPage({ provider }: { provider: DataProvider }) {
  const { submissionId } = useParams();
  return submissionId ? <LegalSubmissionDetailPage provider={provider} submissionId={submissionId} /> : <LegalSubmissionListPage provider={provider} />;
}

function LegalSubmissionListPage({ provider }: { provider: DataProvider }) {
  if (!provider.reviewFlow) return <FixtureLegalSubmissionListPage provider={provider} />;
  return <ConnectedLegalSubmissionListPage provider={provider} />;
}

function ConnectedLegalSubmissionListPage({ provider }: { provider: DataProvider }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const [state, setState] = useState<DataState<import("../api/reviewFlowTypes").LegalSubmissionListResponse>>({ status: "loading" });
  const load = useCallback(() => {
    setState({ status: "loading" });
    if (!provider.reviewFlow) { setState({ status: "not-configured", message: "법무 제출 API가 설정되지 않았습니다." }); return; }
    const query: LegalSubmissionListQuery = {
      status: searchParams.get("status") as LegalSubmissionListQuery["status"] ?? undefined,
      reviewer: searchParams.get("reviewer") ?? undefined,
      decidedPeriod: searchParams.get("decidedPeriod") as LegalSubmissionListQuery["decidedPeriod"] ?? undefined,
      cursor: searchParams.get("cursor") ?? undefined,
    };
    void provider.reviewFlow.listLegalSubmissions(query).then((data) => setState({ status: "ready", data })).catch((error: unknown) => setState({ status: "error", error: { kind: "unknown", message: error instanceof Error ? error.message : "법무 제출 목록을 불러오지 못했습니다." } }));
  }, [provider, searchParams]);
  useEffect(() => { load(); }, [load]);
  const goNext = () => { if (state.status !== "ready" || !state.data.nextCursor) return; const next = new URLSearchParams(searchParams); next.set("cursor", state.data.nextCursor); setSearchParams(next); };
  return <div className="page-stack"><PageHeader eyebrow="LEGAL REVIEW" title="법무 검토 제출" description="광고 문구 검사에서 적합 판정된 법무 검토 요청을 확인합니다." actions={<Button variant="secondary" onClick={load}>새로고침</Button>} />{state.status !== "ready" ? <><StateView state={state} onRetry={load} /><Card><h2>제출 목록</h2><p>조회 후 표시됩니다.</p></Card></> : <><Card><ul className="stack-list">{state.data.items.map((item) => <li key={item.submissionId}><Link to={`/legal-submissions/${item.submissionId}`}><strong>{item.title ?? item.reviewId}</strong><span>{item.legalStatus} · {item.sentAt}</span></Link></li>)}</ul>{state.data.items.length === 0 ? <p>법무 검토 제출이 없습니다.</p> : null}</Card>{state.data.nextCursor ? <div className="list-pagination"><Button variant="secondary" onClick={goNext}>다음 페이지</Button></div> : null}</> }</div>;
}

function FixtureLegalSubmissionListPage({ provider }: { provider: DataProvider }) {
  const [state, setState] = useState<DataState<import("../types/domain").ReviewTask[]>>({ status: "loading" });
  const load = useCallback(() => {
    setState({ status: "loading" });
    void provider.listReviews({ processingStatus: "legal-pending" }).then((result) => {
      if (result.status !== "ready") { setState(result); return; }
      const rows = result.data.filter((task) => task.status === "legal-pending" || task.status === "legal-in-progress" || task.status === "legal-review");
      setState(rows.length > 0 ? { status: "ready", data: rows } : { status: "empty", message: "법무 검토 제출이 없습니다." });
    });
  }, [provider]);
  useEffect(() => { load(); }, [load]);
  return <div className="page-stack"><PageHeader eyebrow="LEGAL REVIEW" title="법무 검토 제출" description="데모 데이터에서 법무 검토 요청을 확인합니다." actions={<Button variant="secondary" onClick={load}>새로고침</Button>} />{state.status !== "ready" ? <StateView state={state} onRetry={load} /> : <Card><ul className="stack-list">{state.data.map((item) => <li key={item.id}><Link to={`/reviews/${item.id}`}><strong>{item.title}</strong><span>{item.status} · {item.sentAt}</span></Link></li>)}</ul>{state.data.length === 0 ? <p>법무 검토 제출이 없습니다.</p> : null}</Card>}</div>;
}

function LegalSubmissionDetailPage({ provider, submissionId }: { provider: DataProvider; submissionId: string }) {
  const navigate = useNavigate();
  const [state, setState] = useState<DataState<ReviewDetail>>({ status: "loading" });
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    if (!provider.reviewFlow) { setState({ status: "not-configured", message: "법무 제출 API가 설정되지 않았습니다." }); return; }
    setState({ status: "loading" });
    void provider.reviewFlow.getLegalSubmission(submissionId).then((detail) => setState({ status: "ready", data: mapLegalSubmissionDetailToDomain(detail) })).catch((reason: unknown) => setState({ status: "error", error: { kind: "unknown", message: reason instanceof Error ? reason.message : "법무 제출을 불러오지 못했습니다." } }));
  }, [provider, submissionId]);
  useEffect(() => { load(); }, [load]);
  const action = async (name: "START_LEGAL_REVIEW" | "SEND_OPINION", opinion?: string) => {
    if (!provider.reviewFlow) return;
    setPending(true); setError(null);
    try { if (name === "START_LEGAL_REVIEW") await provider.reviewFlow.startLegalReview(submissionId); else await provider.reviewFlow.sendLegalOpinion(submissionId, opinion?.trim() ?? ""); load(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "법무 검토 처리에 실패했습니다."); }
    finally { setPending(false); }
  };
  return <div className="page-stack"><PageHeader eyebrow="LEGAL REVIEW" title="법무 검토 상세" actions={<><Link className="button button--secondary" to="/legal-submissions">목록으로</Link>{state.status === "ready" && provider.reviewFlow ? <PdfAction pdfUrl={null} download={() => provider.reviewFlow!.downloadReport(state.data.id, state.data.id)} filename={`legal-report-${state.data.id}.pdf`} /> : null}</>} />{state.status !== "ready" ? <StateView state={state} onRetry={load} /> : <><Card><h2>{state.data.title}</h2><p className="report-copy">{state.data.copy}</p></Card><ReviewAttachments detail={state.data} /><ReviewEvidencePanel detail={state.data} />{error ? <div className="inline-error" role="alert">{error}</div> : null}<ReviewWorkflowActions reviewId={state.data.id} status={state.data.status} judgment={state.data.judgment} role="legal" allowedActions={state.data.allowedActions} onAllowedAction={(next, opinion) => { if (next === "START_LEGAL_REVIEW" || next === "SEND_OPINION") void action(next, opinion); }} onAction={() => undefined} onClose={() => navigate("/legal-submissions")} pending={pending} /></>}</div>;
}
