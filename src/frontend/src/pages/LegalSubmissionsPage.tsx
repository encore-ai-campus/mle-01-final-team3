import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import type { DataProvider } from "../types/api";
import type { DataState, ReviewTask } from "../types/domain";
import { PageHeader } from "../components/layout/PageHeader";
import { Card } from "../components/ui/Card";
import { StateView } from "../components/ui/StateView";
import { LegalReviewInbox } from "./LegalReviewInbox";
import { LegalReviewDetail } from "./LegalReviewDetail";

export function LegalSubmissionsPage({ provider }: { provider: DataProvider }) {
  const { submissionId } = useParams();
  if (!provider.reviewFlow) return <FixtureLegalInbox provider={provider} />;
  return submissionId ? <LegalReviewDetail provider={provider} submissionId={submissionId} /> : <LegalReviewInbox provider={provider} />;
}

function FixtureLegalInbox({ provider }: { provider: DataProvider }) {
  const [state, setState] = useState<DataState<ReviewTask[]>>({ status: "loading" });
  const load = useCallback(() => {
    setState({ status: "loading" });
    void provider.listReviews({ processingStatus: "legal-pending" }).then((result) => {
      setState(result.status === "ready" ? { status: "ready", data: result.data.filter((item) => item.status.startsWith("legal-")) } : result);
    });
  }, [provider]);
  useEffect(() => { load(); }, [load]);
  return <div className="page-stack"><PageHeader title="검토함" description="마케팅팀이 전송한 보고서를 확인하고 검토 의견을 처리합니다." />{state.status !== "ready" ? <StateView state={state} onRetry={load} /> : <Card><h2>제출 목록</h2>{state.data.length ? <ul className="stack-list">{state.data.map((item) => <li key={item.id}><Link to={`/reviews/${item.id}`}>{item.title}</Link></li>)}</ul> : <div className="report-empty"><strong>검토할 보고서가 없습니다.</strong><p>마케팅팀이 보고서를 전송하면 이곳에 표시됩니다.</p></div>}</Card>}</div>;
}
