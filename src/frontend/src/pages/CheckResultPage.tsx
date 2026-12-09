import { useCallback, useEffect, useRef } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import type { CheckDataProvider } from "../types/api";
import type { CheckAttachment, CheckResult } from "../types/domain";
import { useDataState } from "../hooks/useDataState";
import { PageHeader } from "../components/layout/PageHeader";
import { Card } from "../components/ui/Card";
import { StateView } from "../components/ui/StateView";
import { Badge } from "../components/ui/Badge";
import { FindingList } from "../components/domain/FindingList";
import { CheckReviewWorkflow } from "../components/domain/CheckReviewWorkflow";
import { AttachmentDownload } from "../components/domain/AttachmentDownload";
import { useReviewToast } from "../components/ui/reviewToastContext";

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
  return <div className="page-stack"><PageHeader eyebrow="AD CHECK › RESULT" title="검사 결과" description="법적 판단이 아닌 위반 의심 사전 점검 결과입니다." actions={<><Link className="button button--secondary" to={`/checks/new${search}`}>다시 검사하기</Link>{state.status === "ready" ? <Link className="button" to={`/progress/${state.data.id}${search}`}>진행 상황 보기</Link> : null}</>} />{state.status !== "ready" ? <StateView state={state} onRetry={retry} /> : state.data.reportReady === false ? <RunState result={state.data} onRetry={retry} search={search} /> : <ResultContent result={state.data} search={search} provider={provider} />}</div>;
}

function RunState({ result, onRetry, search }: { result: CheckResult; onRetry: () => void; search: string }) {
  const failed = result.runStatus === "FAILED";
  return <Card><h2>{result.title}</h2><p>AI 심의 상태: <strong>{result.runStatus ?? "확인 중"}</strong></p>
    {failed ? <div className="inline-error" role="alert"><strong>{result.runError?.code ?? "RUN_FAILED"}</strong><p>{result.runError?.message ?? "AI 심의에 실패했습니다."}</p></div>
      : <p role="status">심의 결과를 기다리고 있습니다. 상태를 자동으로 갱신합니다.</p>}
    <div className="workflow-actions"><button className="button button--secondary" type="button" onClick={onRetry}>상태 새로고침</button><Link className="button" to={failed ? `/reviews/${encodeURIComponent(result.reviewId ?? result.id)}${search}` : `/progress/${encodeURIComponent(result.id)}${search}`}>{failed ? "보고서에서 다시 검토" : "진행 상황 보기"}</Link></div>
  </Card>;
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
