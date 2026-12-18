import { useCallback, useEffect } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import type { CheckDataProvider } from "../types/api";
import type { CheckProgress } from "../types/domain";
import { isGuardrailCode } from "../api/errors";
import { useDataState } from "../hooks/useDataState";
import { PageHeader } from "../components/layout/PageHeader";
import { Card } from "../components/ui/Card";
import { StateView } from "../components/ui/StateView";
import { CheckProgressStepper } from "../components/domain/CheckProgressStepper";
import { withRouteContext } from "../utils/routeContext";

export function ProgressPage({ provider }: { provider: CheckDataProvider }) {
  const { checkId = "fixture-check-1" } = useParams();
  const { search } = useLocation();
  const load = useCallback(() => provider.getProgress(checkId), [checkId, provider]);
  const [state, retry] = useDataState<CheckProgress>(load, true);
  const pending = state.status === "ready" && (state.data.runStatus === "QUEUED" || state.data.runStatus === "RUNNING");
  useEffect(() => {
    if (!pending) return;
    const timer = window.setInterval(retry, 4000);
    return () => window.clearInterval(timer);
  }, [pending, retry]);

  return <div className="page-stack">
    <PageHeader eyebrow="PROGRESS" title="진행 상황" description="광고 심의 업무가 지금 어디까지 진행됐는지 확인합니다." actions={<><Link className="button button--secondary" to={withRouteContext(`/checks/${checkId}`, search)}>검사 결과</Link><Link className="button" to={withRouteContext("/reviews", search)}>검토함 보기</Link></>} />
    {state.status !== "ready" ? <StateView state={state} onRetry={retry} /> : <>
      <Card><h2>{state.data.title}</h2><p>현재 단계: <strong>{state.data.steps.find((step) => step.id === state.data.currentStep)?.label ?? state.data.currentStep}</strong></p><CheckProgressStepper steps={state.data.steps} currentStep={state.data.currentStep} /></Card>
      {state.data.runStatus ? <Card><h2>실행 상태</h2><p><strong>{state.data.runStatus}</strong></p>{state.data.error ? <div role="alert">{isGuardrailCode(state.data.error.code) ? null : <p><strong>{state.data.error.code}</strong></p>}<p>{state.data.error.message}</p><p>{state.data.error.retryable ? "재시도 가능" : "재시도 불가"}</p></div> : null}</Card> : null}
      {state.data.history.length > 0 ? <Card><h2>처리 기록</h2><ul className="history-list">{state.data.history.map((item) => <li key={item.id}><time>{item.createdAt}</time><span><strong>{item.actor}</strong>{item.action}</span></li>)}</ul></Card> : null}
    </>}
  </div>;
}
