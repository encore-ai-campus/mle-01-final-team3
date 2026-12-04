import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { DataProvider, ReviewQuery } from "../types/api";
import type { LegalSubmissionListItem } from "../api/reviewFlowTypes";
import type { ReviewStatus, ReviewTask } from "../types/domain";
import { PageHeader } from "../components/layout/PageHeader";
import { Card } from "../components/ui/Card";
import { Button } from "../components/ui/Button";
import { DataTable } from "../components/ui/DataTable";
import { Badge } from "../components/ui/Badge";
import { StateView } from "../components/ui/StateView";
import { ReviewStatusBadge } from "../components/domain/ReviewStatusBadge";
import { withRouteContext } from "../utils/routeContext";
import type { DataState } from "../types/domain";

const statusText = { PENDING: "검토 대기", IN_REVIEW: "검토 중", OPINION_SENT: "검토 완료" } as const;
const decisionText = { SUITABLE: "적합", UNSUITABLE: "부적합" } as const;
type InboxStatus = keyof typeof statusText;
type InboxMode = "marketing" | "legal";
interface InboxRow {
  submissionId: string;
  title: string;
  decision: "SUITABLE" | "UNSUITABLE" | null;
  status: InboxStatus | ReviewStatus;
  reviewerName: string | null;
  authorName: string | null;
  sentAt: string;
  decidedAt: string | null;
  detailPath: string;
  editPath?: string;
}

function fromApi(item: LegalSubmissionListItem): InboxRow {
  return {
    submissionId: item.submissionId, title: item.title ?? item.reviewId, decision: item.decision,
    status: item.legalStatus, reviewerName: item.reviewer?.name ?? null, authorName: null,
    sentAt: item.sentAt, decidedAt: item.decidedAt,
    detailPath: `/legal-submissions/${encodeURIComponent(item.submissionId)}`,
  };
}

function fromFixture(item: ReviewTask): InboxRow {
  return {
    submissionId: item.id, title: item.title,
    decision: item.judgment === "approved" ? "SUITABLE" : item.judgment === "rejected" ? "UNSUITABLE" : null,
    status: item.status === "legal-pending" ? "PENDING" : item.status === "legal-in-progress" ? "IN_REVIEW" : "OPINION_SENT",
    reviewerName: item.assignee, authorName: item.author, sentAt: item.sentAt, decidedAt: item.processedAt,
    detailPath: `/reviews/${encodeURIComponent(item.id)}`,
  };
}

function fromMarketing(item: ReviewTask): InboxRow {
  return {
    submissionId: item.id, title: item.title,
    decision: item.judgment === "approved" ? "SUITABLE" : item.judgment === "rejected" ? "UNSUITABLE" : null,
    status: item.status, reviewerName: item.assignee, authorName: item.author,
    sentAt: item.sentAt, decidedAt: item.processedAt,
    detailPath: `/reviews/${encodeURIComponent(item.id)}`,
    editPath: `/reviews/${encodeURIComponent(item.id)}?edit=true`,
  };
}

const marketingStatuses = [
  { value: "waiting", label: "검토 대기" },
  { value: "in-progress", label: "검토 중" },
  { value: "marketing-completed-approved", label: "[마케팅]검토 완료(적합)" },
  { value: "marketing-completed-rejected", label: "[마케팅]검토 완료(부적합)" },
  { value: "legal-pending", label: "[법무]검토 대기" },
  { value: "legal-in-progress", label: "[법무]검토 중" },
  { value: "completed", label: "처리 완료" },
  { value: "marketing-cancelled", label: "[마케팅]심의 취소" },
];

export function ReviewInbox({ provider, mode }: { provider: DataProvider; mode: InboxMode }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const [state, setState] = useState<DataState<InboxRow[]>>({ status: "loading" });
  const [revision, setRevision] = useState(0);
  const reviewer = searchParams.get("reviewer") ?? undefined;
  const decidedPeriod = searchParams.get("decidedPeriod") as "TODAY" | "LAST_7_DAYS" | null;
  const backendStatus = searchParams.get("status") as "PENDING" | "IN_REVIEW" | "OPINION_SENT" | null;
  const marketingStatus = searchParams.get("processingStatus") ?? undefined;
  const assignee = searchParams.get("assignee") ?? undefined;
  const action = searchParams.get("action") as ReviewQuery["action"] ?? undefined;
  const load = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    const flow = provider.reviewFlow;
    let active = true;
    setState({ status: "loading" });
    if (mode === "marketing") {
      void (async () => {
        const items: ReviewTask[] = [];
        const seen = new Set<string>();
        let cursor: string | undefined;
        do {
          const response = await provider.listReviews({ assignee, action, processingStatus: marketingStatus, cursor, limit: 100 });
          if (response.status === "empty") { if (active) setState({ status: "ready", data: items.map(fromMarketing) }); return; }
          if (response.status !== "ready") { if (active) setState(response); return; }
          items.push(...response.data);
          const nextCursor = (response.data as ReviewTask[] & { nextCursor?: string | null }).nextCursor;
          if (!nextCursor || seen.has(nextCursor)) break;
          seen.add(nextCursor);
          cursor = nextCursor;
        } while (cursor);
        if (active) setState({ status: "ready", data: items.map(fromMarketing) });
      })().catch((reason: unknown) => {
        if (active) setState({ status: "error", error: { kind: "unknown", message: reason instanceof Error ? reason.message : "검토함을 불러오지 못했습니다." } });
      });
      return () => { active = false; };
    }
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
  }, [provider, mode, backendStatus, reviewer, decidedPeriod, marketingStatus, assignee, action, revision]);

  const query = searchParams.get(mode === "marketing" ? "search" : "q") ?? "";
  const selectedDecision = searchParams.get(mode === "marketing" ? "aiJudgment" : "decision") ?? "";
  const decision = mode === "marketing" ? selectedDecision === "approved" ? "SUITABLE" : selectedDecision === "rejected" ? "UNSUITABLE" : "" : selectedDecision;
  const selectedStatus = searchParams.get(mode === "marketing" ? "processingStatus" : "status") ?? "";
  const status = mode === "marketing" && selectedStatus.startsWith("legal-completed") ? "completed" : selectedStatus;
  const pageSizeValue = Number(searchParams.get("limit") ?? "10");
  const pageSize = [10, 20, 50].includes(pageSizeValue) ? pageSizeValue : 10;
  const pageValue = Number(searchParams.get("page") ?? "1");
  const page = Number.isInteger(pageValue) && pageValue > 0 ? pageValue : 1;
  const filtered = useMemo(() => state.status !== "ready" ? [] : state.data.filter((item) => {
    const textMatch = !query || [item.title, mode === "marketing" ? item.authorName : item.reviewerName].some((value) => value?.toLocaleLowerCase().includes(query.toLocaleLowerCase()));
    const statusMatch = !status || item.status === status;
    return textMatch && (!decision || item.decision === decision) && statusMatch;
  }), [state, query, decision, status, mode]);
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  const currentPage = Math.min(page, pageCount);
  const rows = filtered.slice((currentPage - 1) * pageSize, currentPage * pageSize);
  const update = (key: string, value: string) => {
    const next = new URLSearchParams(searchParams);
    const actualKey = mode === "marketing" ? key === "q" ? "search" : key === "decision" ? "aiJudgment" : key === "status" ? "processingStatus" : key : key;
    const actualValue = mode === "marketing" && key === "decision" ? value === "SUITABLE" ? "approved" : value === "UNSUITABLE" ? "rejected" : "" : value;
    if (actualValue) next.set(actualKey, actualValue); else next.delete(actualKey);
    next.delete("page");
    setSearchParams(next);
  };
  const goPage = (nextPage: number) => {
    const next = new URLSearchParams(searchParams);
    next.set("page", String(nextPage));
    setSearchParams(next);
  };

  return <div className="page-stack">
    <PageHeader title="검토함" description={mode === "legal" ? "마케팅팀이 전송한 보고서를 확인하고 검토 의견을 처리합니다." : "광고 문구 검사 보고서와 법무팀 의견을 확인합니다."} />
    {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : null}
    {state.status === "not-configured" && mode === "marketing" ? <Link className="button button--secondary" to="/reviews?demo=true">데모 보고서 확인</Link> : null}
    <Card>
      <h2>보고서 목록</h2>
      <div className="legal-filters">
        <input aria-label={mode === "marketing" ? "보고서명 또는 작성자 검색" : "보고서명 또는 담당자 검색"} placeholder={mode === "marketing" ? "보고서명 또는 작성자 검색" : "보고서명 또는 담당자 검색"} value={query} onChange={(event) => update("q", event.target.value)} />
        <select aria-label="AI 판정" value={decision} onChange={(event) => update("decision", event.target.value)}><option value="">AI 판정: 전체</option><option value="SUITABLE">적합</option><option value="UNSUITABLE">부적합</option></select>
        <select aria-label="처리 상태" value={status} onChange={(event) => update("status", event.target.value)}><option value="">처리 상태: 전체</option>{(mode === "legal" ? [{ value: "PENDING", label: "검토 대기" }, { value: "IN_REVIEW", label: "검토 중" }, { value: "OPINION_SENT", label: "검토 완료" }] : marketingStatuses).map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select>
        <select aria-label="페이지당 표시수" value={pageSize} onChange={(event) => update("limit", event.target.value)}><option value="10">10개씩</option><option value="20">20개씩</option><option value="50">50개씩</option></select>
        <Button variant="secondary" onClick={load}>새로고침</Button>
      </div>
      {state.status === "ready" ? <DataTable rows={rows} getRowKey={(item) => item.submissionId} emptyState={<div className="report-empty"><strong>검토할 보고서가 없습니다.</strong><p>{mode === "legal" ? "마케팅팀이 보고서를 전송하면 이곳에 표시됩니다." : "광고 문구 검토를 시작하면 이곳에 표시됩니다."}</p></div>} columns={[
        { key: "title", header: "보고서", render: (item) => item.title },
        { key: "decision", header: "AI 판정", render: (item) => <Badge tone={item.decision === "SUITABLE" ? "success" : item.decision === "UNSUITABLE" ? "danger" : "neutral"}>{item.decision ? decisionText[item.decision] : "판정 보류"}</Badge> },
        { key: "status", header: "처리 상태", render: (item) => mode === "legal" ? <Badge tone={item.status === "OPINION_SENT" ? "success" : item.status === "IN_REVIEW" ? "info" : "neutral"}>{statusText[item.status as InboxStatus]}</Badge> : <ReviewStatusBadge status={item.status as ReviewStatus} judgment={item.decision === "SUITABLE" ? "approved" : item.decision === "UNSUITABLE" ? "rejected" : "pending"} /> },
        { key: "reviewer", header: "담당자", render: (item) => item.reviewerName ?? "—" },
        { key: "sent", header: "접수일", render: (item) => item.sentAt.slice(0, 10) },
        { key: "decided", header: "처리일", render: (item) => item.decidedAt?.slice(0, 10) ?? "—" },
        { key: "view", header: "", render: (item) => <span className="inbox-row-actions">{item.editPath ? <Link className="button button--secondary" to={withRouteContext(item.editPath, searchParams.toString())}>수정</Link> : null}<Link className="button button--secondary" to={withRouteContext(item.detailPath, searchParams.toString())}>결과 보기</Link></span> },
      ]} /> : <div className="table-empty">조회 후 표시됩니다.</div>}
      {state.status === "ready" && filtered.length > 0 ? <div className="list-pagination"><Button variant="secondary" disabled={currentPage === 1} onClick={() => goPage(currentPage - 1)}>이전</Button><span>{currentPage} / {pageCount}</span><Button variant="secondary" disabled={currentPage >= pageCount} onClick={() => goPage(currentPage + 1)}>다음</Button></div> : null}
    </Card>
    <p className="field__hint">{mode === "legal" ? "검토 대기: 법무팀 미열람 · 검토 중: 담당자가 확인 중 · 검토 완료: 법무팀 의견 전송 완료" : "검토 대기: AI 검사 전 · 검토 중: AI 검사 중 · 검토 완료: 보고서 생성 또는 법무 의견 확인"}</p>
  </div>;
}
