import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import type { CheckDataProvider } from "../types/api";
import type { CheckAttachment, CheckResult } from "../types/domain";
import { isGuardrailCode } from "../api/errors";
import { useDataState } from "../hooks/useDataState";
import { PageHeader } from "../components/layout/PageHeader";
import { Card } from "../components/ui/Card";
import { StateView } from "../components/ui/StateView";
import { Badge } from "../components/ui/Badge";
import { FindingList } from "../components/domain/FindingList";
import { CheckReviewWorkflow } from "../components/domain/CheckReviewWorkflow";
import { AttachmentDownload } from "../components/domain/AttachmentDownload";
import { useReviewToast } from "../components/ui/reviewToastContext";
import { Icon } from "../components/ui/Icon";
import { InferenceTrace } from "../components/domain/InferenceTrace";
import type { ReviewFlowApi } from "../api/reviewFlowApi";

export function CheckResultPage({ provider }: { provider: CheckDataProvider }) {
  // 재심의는 같은 주소(/checks/{reviewId})로 다시 이동한다. 주소가 같아도 화면을 처음부터 다시 불러오도록 이동마다 새로 만든다.
  const { key } = useLocation();
  return <CheckResultView key={key} provider={provider} />;
}

function CheckResultView({ provider }: { provider: CheckDataProvider }) {
  const { checkId = "" } = useParams();
  const location = useLocation();
  const { search } = location;
  const { showToast } = useReviewToast();
  const navigate = useNavigate();
  const notifiedLocation = useRef<string | null>(null);
  const load = useCallback(() => provider.getResult(checkId), [checkId, provider]);
  const [state, retry] = useDataState<CheckResult>(load, true);
  const pending = state.status === "ready" && state.data.reportReady === false && (state.data.runStatus === "QUEUED" || state.data.runStatus === "RUNNING" || state.data.runStatus === "SUCCEEDED");
  useEffect(() => {
    if (notifiedLocation.current === location.key || !(location.state as { reviewNoticePending?: boolean } | null)?.reviewNoticePending || state.status !== "ready" || state.data.reportReady === false) return;
    notifiedLocation.current = location.key;
    const version = state.data.reportVersion;
    showToast("success", version ? `${version}차 심의 결과가 검토함에 저장되었습니다.` : "심의 결과가 검토함에 저장되었습니다.");
  }, [location.key, location.state, showToast, state]);
  useEffect(() => {
    if (!pending) return;
    const timer = window.setInterval(retry, 4000);
    return () => window.clearInterval(timer);
  }, [pending, retry]);

  const waiting = state.status === "ready" && state.data.reportReady === false;
  // 실제 API 모드: 진행 중·완료 모두 같은 화면에서 실시간 추론 경로를 보여 주고, 끝나면 [보고서 보기] (시안 Main)
  if (state.status === "ready" && provider.opensReviewReport && provider.reviewFlow && state.data.runId && state.data.reviewId) {
    return <LiveTracePage result={state.data} reviewFlow={provider.reviewFlow} search={search} />;
  }
  if (waiting) return <div className="page-stack run-wait-page"><PageHeader title="AI 심의 보고서" description="광고 문구의 판단 결과와 근거를 확인합니다." back={{ label: "검토함으로", href: `/reviews${search}`, onClick: () => navigate(`/reviews${search}`) }} /><RunState result={state.data} search={search} reviewFlow={provider.reviewFlow} /></div>;
  return <div className="page-stack"><PageHeader title="검사 결과" description="법적 판단이 아닌 위반 의심 사전 점검 결과입니다." actions={<><Link className="button button--secondary" to={`/checks/new${search}`}>다시 검사하기</Link>{state.status === "ready" ? <Link className="button" to={`/progress/${state.data.id}${search}`}>진행 상황 보기</Link> : null}</>} />{state.status !== "ready" ? <StateView state={state} /> : state.data.reportReady === false ? <RunState result={state.data} search={search} reviewFlow={provider.reviewFlow} /> : <ResultContent result={state.data} search={search} provider={provider} />}</div>;
}

function LiveTracePage({ result, reviewFlow, search }: { result: CheckResult; reviewFlow: ReviewFlowApi; search: string }) {
  const failed = result.runStatus === "FAILED";
  const done = result.reportReady !== false || failed;
  const reportHref = `/reviews/${encodeURIComponent(result.reviewId ?? result.id)}${search}`;
  // 보고서 버튼은 추론 경로가 판정까지 다 그려진 뒤에 띄운다 (상태 조회 4초와 경로 조회 1초가 따로 돌아 순서가 뒤바뀌던 문제, 12/31)
  const [traceSettled, setTraceSettled] = useState(false);
  const settleTrace = useCallback(() => setTraceSettled(true), []);
  // 경로 조회가 계속 실패해도 버튼이 영영 안 뜨지 않게, 심의가 끝나고 6초 뒤에는 띄운다
  const reportReady = result.reportReady !== false;
  useEffect(() => {
    if (!reportReady) return;
    const timer = window.setTimeout(settleTrace, 6000);
    return () => window.clearTimeout(timer);
  }, [reportReady, settleTrace]);
  const hierarchies = result.findings.flatMap((finding) => finding.evidence.flatMap((item) => item.hierarchy ? [item.hierarchy] : []));
  return <div className="page-stack trace-page">
    <PageHeader title="검사 결과" description="법적 판단이 아닌 위반 의심 사전 점검 결과입니다." actions={<Link className="button button--secondary" to={`/checks/new${search}`}>다시 검사하기</Link>} />
    <section className="card trace-card" aria-live="polite">
      <h2>{result.title}</h2>
      <InferenceTrace reviewFlow={reviewFlow} runId={result.runId!} mode="marketing" adCopy={result.copy} hierarchies={hierarchies} finished={done} errorCode={result.runError?.code} onSettled={settleTrace} />
      {failed ? <div className="trace-banner trace-banner--bad" role="alert"><span><strong>AI 심의에 실패했습니다.</strong> {result.runError?.message ?? ""}</span><Link className="button" to={reportHref}>보고서에서 다시 검토</Link></div>
        : result.reportReady !== false && traceSettled ? <div className="trace-banner" role="status"><span>심의가 끝났습니다. 보고서를 불러옵니다.</span><Link className="button" to={reportHref}>보고서 보기</Link></div>
        : traceSettled ? <div className="trace-banner" role="status"><span style={{ display: "flex", alignItems: "center", gap: 10 }}><span className="run-wait__spinner" style={{ display: "inline-block", width: 18, height: 18, borderWidth: 2 }} aria-hidden="true" />AI 판정이 끝났습니다. 보고서를 만드는 중입니다.</span></div>
        : null /* 상태는 4초마다 자동으로 다시 불러온다 (12/24 새로고침 버튼 제거). 판정이 끝나고 보고서가 준비되기 전까지는 만드는 중 표시 (12/31) */}
    </section>
  </div>;
}

const runStatusLabel: Record<string, string> = { QUEUED: "심의 대기 중", RUNNING: "AI 심의 중", SUCCEEDED: "보고서 정리 중", FAILED: "AI 심의 실패" };

function RunState({ result, search, reviewFlow }: { result: CheckResult; search: string; reviewFlow?: ReviewFlowApi | null }) {
  const failed = result.runStatus === "FAILED";
  const status = result.runStatus ?? "확인 중";
  return <section className="card run-wait" aria-live="polite">
    <div className="run-wait__head">
      {failed ? <span className="run-wait__icon run-wait__icon--error" aria-hidden="true"><Icon name="close" size={16} strokeWidth={2.2} /></span> : <span className="run-wait__spinner" aria-hidden="true" />}
      <div>
        <h2>{failed ? "AI 심의에 실패했습니다" : "AI가 광고 문구를 심의하고 있습니다"}</h2>
        <p>{result.title} · {runStatusLabel[status] ?? "확인 중"} <span className="run-wait__code">{status}</span></p>
      </div>
    </div>
    {failed ? <div className="banner banner--bad" role="alert"><Icon name="info" size={16} /><span>{isGuardrailCode(result.runError?.code) ? null : <><strong>{result.runError?.code ?? "RUN_FAILED"}</strong> </>}{result.runError?.message ?? "AI 심의에 실패했습니다."}</span></div>
      : <div className="note"><Icon name="info" size={16} /><span role="status">심의 단계별 중간 결과가 아래에 실시간으로 쌓입니다.</span></div>}
    {reviewFlow && result.runId ? <InferenceTrace reviewFlow={reviewFlow} runId={result.runId} mode="marketing" adCopy={result.copy} errorCode={result.runError?.code} /> : null}
    <div className="actions"><Link className="button" to={failed ? `/reviews/${encodeURIComponent(result.reviewId ?? result.id)}${search}` : `/progress/${encodeURIComponent(result.id)}${search}`}>{failed ? "보고서에서 다시 검토" : "진행 상황 보기"}</Link></div>
  </section>;
}

function CheckAttachments({ attachments, provider }: { attachments: CheckAttachment[]; provider: CheckDataProvider }) {
  if (attachments.length === 0) return null;
  return <Card><h2>첨부 파일</h2><ul>{attachments.map((file) => <li key={file.id}>
    <AttachmentDownload name={file.name} href={file.downloadUrl} download={provider.downloadAttachment ? () => provider.downloadAttachment!(file.id) : undefined} />
  </li>)}</ul></Card>;
}

function ResultContent({ result, search, provider }: { result: CheckResult; search: string; provider: CheckDataProvider }) {
  const counts = { violation: result.findings.filter((finding) => finding.severity === "violation-suspected").length, ambiguous: result.findings.filter((finding) => finding.severity === "ambiguous").length, safe: result.findings.filter((finding) => finding.severity === "safe").length };
  return <><div className="result-summary"><Badge tone="danger">{`위반 의심 ${counts.violation}`}</Badge><Badge tone="warning">{`애매 ${counts.ambiguous}`}</Badge><Badge tone="success">{`안전 ${counts.safe}`}</Badge></div><Card><p className="page-header__eyebrow">내 광고 문구</p><h2>{result.title}</h2><p className="report-copy">{result.copy}</p><p>{result.productType} · {result.ingredient} · {result.channel}</p></Card><CheckAttachments attachments={result.attachments} provider={provider} /><FindingList findings={result.findings} />{result.reviewId ? <CheckReviewWorkflow result={result} provider={provider} /> : null}<Card className="next-step"><strong>다음 단계</strong><p>{result.nextStep}</p><div className="next-step__actions">{result.reviewId ? <Link className="button" to={`/reviews/${result.reviewId}${search}`}>검토 보고서 보기</Link> : null}<Link className="button button--secondary" to={`/reviews${search}`}>검토함 보기</Link></div></Card></>;
}
