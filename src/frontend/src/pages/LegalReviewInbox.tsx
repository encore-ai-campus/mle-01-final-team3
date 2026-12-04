import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { DataProvider } from "../types/api";
import type { LegalSubmissionListItem } from "../api/reviewFlowTypes";
import type { ReviewTask } from "../types/domain";
import { PageHeader } from "../components/layout/PageHeader";
import { Card } from "../components/ui/Card";
import { Button } from "../components/ui/Button";
import { DataTable } from "../components/ui/DataTable";
import { Badge } from "../components/ui/Badge";
import { StateView } from "../components/ui/StateView";
import type { DataState } from "../types/domain";

const statusText = { PENDING: "검토 대기", IN_REVIEW: "검토 중", OPINION_SENT: "검토 완료" } as const;
const decisionText = { SUITABLE: "적합", UNSUITABLE: "부적합" } as const;
type InboxStatus = keyof typeof statusText;
interface InboxRow {
  submissionId: string;
  title: string;
  decision: "SUITABLE" | "UNSUITABLE" | null;
  legalStatus: InboxStatus;
  reviewerName: string | null;
  sentAt: string;
  decidedAt: string | null;
  detailPath: string;
}

function fromApi(item: LegalSubmissionListItem): InboxRow {
  return {
    submissionId: item.submissionId, title: item.title ?? item.reviewId, decision: item.decision,
    legalStatus: item.legalStatus, reviewerName: item.reviewer?.name ?? null,
    sentAt: item.sentAt, decidedAt: item.decidedAt,
    detailPath: `/legal-submissions/${encodeURIComponent(item.submissionId)}`,
  };
}

function fromFixture(item: ReviewTask): InboxRow {
  return {
    submissionId: item.id, title: item.title,
    decision: item.judgment === "approved" ? "SUITABLE" : item.judgment === "rejected" ? "UNSUITABLE" : null,
    legalStatus: item.status === "legal-pending" ? "PENDING" : item.status === "legal-in-progress" ? "IN_REVIEW" : "OPINION_SENT",
    reviewerName: item.assignee, sentAt: item.sentAt, decidedAt: item.processedAt,
    detailPath: `/reviews/${encodeURIComponent(item.id)}`,
  };
}

export function LegalReviewInbox({ provider }: { provider: DataProvider }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const [state, setState] = useState<DataState<InboxRow[]>>({ status: "loading" });
  const [revision, setRevision] = useState(0);
  const reviewer = searchParams.get("reviewer") ?? undefined;
  const decidedPeriod = searchParams.get("decidedPeriod") as "TODAY" | "LAST_7_DAYS" | null;
  const backendStatus = searchParams.get("status") as "PENDING" | "IN_REVIEW" | "OPINION_SENT" | null;
  const load = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    const flow = provider.reviewFlow;
    let active = true;
    setState({ status: "loading" });
    if (!flow) {
      void provider.listReviews({ processingStatus: "legal-pending" }).then((result) => {
        if (active) setState(result.status === "ready" ? { status: "ready", data: result.data.filter((item) => item.status.startsWith("legal-")).map(fromFixture) } : result);
      }).catch((reason: unknown) => {
        if (active) setState({ status: "error", error: { kind: "unknown", message: reason instanceof Error ? reason.message : "검토함을 불러오지 못했습니다." } });
      });
      return () => { active = false; };
    }
    void (async () => {
      const items: LegalSubmissionListItem[] = [];
      const seen = new Set<string>();
      let cursor: string | undefined;
      do {
        const page = await flow.listLegalSubmissions({ status: backendStatus ?? undefined, reviewer, decidedPeriod: decidedPeriod ?? undefined, cursor, limit: 100 });
        items.push(...page.items);
        if (!page.nextCursor || seen.has(page.nextCursor)) break;
        seen.add(page.nextCursor);
        cursor = page.nextCursor;
      } while (cursor);
      if (active) setState({ status: "ready", data: items.map(fromApi) });
    })().catch((reason: unknown) => {
      if (active) setState({ status: "error", error: { kind: "unknown", message: reason instanceof Error ? reason.message : "검토함을 불러오지 못했습니다." } });
    });
    return () => { active = false; };
  }, [provider, backendStatus, reviewer, decidedPeriod, revision]);

  const query = searchParams.get("q") ?? "";
  const decision = searchParams.get("decision") ?? "";
  const status = searchParams.get("status") ?? "";
  const pageSizeValue = Number(searchParams.get("limit") ?? "10");
  const pageSize = [10, 20, 50].includes(pageSizeValue) ? pageSizeValue : 10;
  const pageValue = Number(searchParams.get("page") ?? "1");
  const page = Number.isInteger(pageValue) && pageValue > 0 ? pageValue : 1;
  const filtered = useMemo(() => state.status !== "ready" ? [] : state.data.filter((item) => {
    const textMatch = !query || [item.title, item.reviewerName].some((value) => value?.toLocaleLowerCase().includes(query.toLocaleLowerCase()));
    return textMatch && (!decision || item.decision === decision) && (!status || item.legalStatus === status);
  }), [state, query, decision, status]);
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  const currentPage = Math.min(page, pageCount);
  const rows = filtered.slice((currentPage - 1) * pageSize, currentPage * pageSize);
  const update = (key: string, value: string) => {
    const next = new URLSearchParams(searchParams);
    if (value) next.set(key, value); else next.delete(key);
    next.delete("page");
    setSearchParams(next);
  };
  const goPage = (nextPage: number) => {
    const next = new URLSearchParams(searchParams);
    next.set("page", String(nextPage));
    setSearchParams(next);
  };

  return <div className="page-stack">
    <PageHeader title="검토함" description="마케팅팀이 전송한 보고서를 확인하고 검토 의견을 처리합니다." />
    {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : null}
    <Card>
      <h2>제출 목록</h2>
      <div className="legal-filters">
        <input aria-label="보고서명 또는 담당자 검색" placeholder="보고서명 또는 담당자 검색" value={query} onChange={(event) => update("q", event.target.value)} />
        <select aria-label="AI 판정" value={decision} onChange={(event) => update("decision", event.target.value)}><option value="">AI 판정: 전체</option><option value="SUITABLE">적합</option><option value="UNSUITABLE">부적합</option></select>
        <select aria-label="처리 상태" value={status} onChange={(event) => update("status", event.target.value)}><option value="">처리 상태: 전체</option><option value="PENDING">검토 대기</option><option value="IN_REVIEW">검토 중</option><option value="OPINION_SENT">검토 완료</option></select>
        <select aria-label="페이지당 표시수" value={pageSize} onChange={(event) => update("limit", event.target.value)}><option value="10">10개씩</option><option value="20">20개씩</option><option value="50">50개씩</option></select>
        <Button variant="secondary" onClick={load}>새로고침</Button>
      </div>
      {state.status === "ready" ? <DataTable rows={rows} getRowKey={(item) => item.submissionId} emptyState={<div className="report-empty"><strong>검토할 보고서가 없습니다.</strong><p>마케팅팀이 보고서를 전송하면 이곳에 표시됩니다.</p></div>} columns={[
        { key: "title", header: "보고서", render: (item) => item.title },
        { key: "decision", header: "AI 판정", render: (item) => <Badge tone={item.decision === "SUITABLE" ? "success" : item.decision === "UNSUITABLE" ? "danger" : "neutral"}>{item.decision ? decisionText[item.decision] : "판정 보류"}</Badge> },
        { key: "status", header: "처리 상태", render: (item) => <Badge tone={item.legalStatus === "OPINION_SENT" ? "success" : item.legalStatus === "IN_REVIEW" ? "info" : "neutral"}>{statusText[item.legalStatus]}</Badge> },
        { key: "reviewer", header: "담당자", render: (item) => item.reviewerName ?? "—" },
        { key: "sent", header: "접수일", render: (item) => item.sentAt.slice(0, 10) },
        { key: "decided", header: "처리일", render: (item) => item.decidedAt?.slice(0, 10) ?? "—" },
        { key: "view", header: "", render: (item) => <Link className="button button--secondary" to={item.detailPath}>결과 보기</Link> },
      ]} /> : <div className="table-empty">조회 후 표시됩니다.</div>}
      {state.status === "ready" && filtered.length > 0 ? <div className="list-pagination"><Button variant="secondary" disabled={currentPage === 1} onClick={() => goPage(currentPage - 1)}>이전</Button><span>{currentPage} / {pageCount}</span><Button variant="secondary" disabled={currentPage >= pageCount} onClick={() => goPage(currentPage + 1)}>다음</Button></div> : null}
    </Card>
    <p className="field__hint">검토 대기: 법무팀 미열람 · 검토 중: 담당자가 확인 중 · 검토 완료: 법무팀 의견 전송 완료</p>
  </div>;
}
