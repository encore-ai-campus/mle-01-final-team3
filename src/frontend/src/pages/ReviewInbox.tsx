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
import { withRouteContext } from "../utils/routeContext";
import type { DataState } from "../types/domain";

const statusText = { PENDING: "검토 대기", IN_REVIEW: "검토 중", OPINION_SENT: "검토 의견 전송" } as const;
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
  category?: string;
  version?: number | null;
  legalStatus?: string | null;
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
    submissionId: item.submissionId ?? item.id, title: item.title,
    decision: item.judgment === "approved" ? "SUITABLE" : item.judgment === "rejected" ? "UNSUITABLE" : null,
    status: item.status === "legal-pending" ? "PENDING" : item.status === "legal-in-progress" ? "IN_REVIEW" : "OPINION_SENT",
    reviewerName: item.assignee, authorName: item.author, sentAt: item.sentAt, decidedAt: item.processedAt,
    detailPath: `/reviews/${encodeURIComponent(item.id)}`,
  };
}

function fromMarketing(item: ReviewTask): InboxRow {
  return {
    submissionId: item.submissionId ?? item.id, title: item.title,
    decision: item.judgment === "approved" ? "SUITABLE" : item.judgment === "rejected" ? "UNSUITABLE" : null,
    status: item.status, reviewerName: item.assignee, authorName: item.author,
    sentAt: item.sentAt, decidedAt: item.processedAt,
    detailPath: `/reviews/${encodeURIComponent(item.id)}`,
    editPath: `/reviews/${encodeURIComponent(item.id)}?edit=true`,
    category: item.category, version: item.version, legalStatus: item.legalStatus,
  };
}

export function ReviewInbox({ provider, mode }: { provider: DataProvider; mode: InboxMode }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const [state, setState] = useState<DataState<InboxRow[]>>({ status: "loading" });
  const [revision, setRevision] = useState(0);
  const reviewer = searchParams.get("reviewer") ?? undefined;
  const decidedPeriod = searchParams.get("decidedPeriod") as "TODAY" | "LAST_7_DAYS" | null;
  const backendStatus = searchParams.get("status") as "PENDING" | "IN_REVIEW" | "OPINION_SENT" | null;
  const marketingStatus = searchParams.get("processingStatus") ?? undefined;
  const marketingJudgment = searchParams.get("aiJudgment");
  const assignee = searchParams.get("assignee") ?? undefined;
  const action = searchParams.get("action") as ReviewQuery["action"] ?? undefined;
  const category = searchParams.get("category") ?? "";
  const legalStage = searchParams.get("legalStage") ?? "";
  const authorQuery = searchParams.get("author") ?? "";
  const reviewerNameQuery = searchParams.get("reviewerName") ?? "";
  const decidedDate = searchParams.get("decidedDate") ?? "";
  const load = useCallback(() => setRevision((value) => value + 1), []);
  useEffect(() => {
    window.addEventListener("review-inbox-refresh", load);
    return () => window.removeEventListener("review-inbox-refresh", load);
  }, [load]);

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
          const response = await provider.listReviews({ view: "ALL", assignee, action, processingStatus: marketingStatus, aiJudgment: marketingJudgment === "approved" || marketingJudgment === "rejected" ? marketingJudgment : undefined, cursor, limit: 100 });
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
  }, [provider, mode, backendStatus, reviewer, decidedPeriod, marketingStatus, marketingJudgment, assignee, action, revision]);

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
    const categoryMatch = !category || item.category === category;
    const stageMatch = !legalStage || item.legalStatus === legalStage;
    const authorMatch = !authorQuery || item.authorName?.toLocaleLowerCase().includes(authorQuery.toLocaleLowerCase());
    const reviewerMatch = !reviewerNameQuery || item.reviewerName?.toLocaleLowerCase().includes(reviewerNameQuery.toLocaleLowerCase());
    const decidedMatch = !decidedDate || item.decidedAt?.slice(0, 10) === decidedDate;
    return textMatch && (!decision || item.decision === decision) && statusMatch && categoryMatch && stageMatch && authorMatch && reviewerMatch && decidedMatch;
  }), [state, query, decision, status, mode, category, legalStage, authorQuery, reviewerNameQuery, decidedDate]);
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
    <PageHeader title="검토함" description={mode === "legal" ? "적합 보고서를 확인하고 검토 의견을 처리합니다." : "마케팅팀이 작성한 광고 문구 보고서를 확인합니다."} actions={mode === "marketing" ? <Link className="button" to="/checks/new">+ 새 검토</Link> : null} />
    {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : null}
    {state.status === "not-configured" && mode === "marketing" ? <Link className="button button--secondary" to="/reviews?demo=true">데모 보고서 확인</Link> : null}
    <Card>
      <><h2>보고서 목록</h2><div className="legal-filters">
        <input aria-label={mode === "marketing" ? "보고서명 또는 작성자 검색" : "보고서명 또는 담당자 검색"} placeholder={mode === "marketing" ? "보고서명 또는 작성자 검색" : "보고서명 또는 담당자 검색"} value={query} onChange={(event) => update("q", event.target.value)} />
        {mode === "marketing" ? <><select aria-label="분류" value={category} onChange={(event) => update("category", event.target.value)}><option value="">분류: 전체</option><option value="HEALTH_FUNCTIONAL_FOOD">건강기능식품</option><option value="GENERAL_FOOD">일반식품</option><option value="CHILDREN_PREFERRED_FOOD">어린이기호식품</option></select><select aria-label="검토 단계" value={legalStage} onChange={(event) => update("legalStage", event.target.value)}><option value="">검토 단계: 전체</option><option value="PENDING">검토 대기</option><option value="IN_REVIEW">검토 중</option><option value="OPINION_SENT">검토 의견 전송</option></select><input aria-label="담당자" placeholder="담당자" value={authorQuery} onChange={(event) => update("author", event.target.value)} /></> : <><select aria-label="AI 판정" value={decision} onChange={(event) => update("decision", event.target.value)}><option value="">AI 판정: 전체</option><option value="SUITABLE">적합</option><option value="UNSUITABLE">부적합</option></select><select aria-label="처리 상태" value={status} onChange={(event) => update("status", event.target.value)}><option value="">처리 상태: 전체</option>{[{ value: "PENDING", label: "검토 대기" }, { value: "IN_REVIEW", label: "검토 중" }, { value: "OPINION_SENT", label: "검토 의견 전송" }].map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select><input aria-label="담당자" placeholder="담당자" value={reviewerNameQuery} onChange={(event) => update("reviewerName", event.target.value)} /><input aria-label="의견 전송일" type="date" value={decidedDate} onChange={(event) => update("decidedDate", event.target.value)} /></>}
        <select aria-label="페이지당 표시수" value={pageSize} onChange={(event) => update("limit", event.target.value)}><option value="10">10개씩</option><option value="20">20개씩</option><option value="50">50개씩</option></select>
        <Button variant="secondary" onClick={load}>새로고침</Button>
      </div></>
      {state.status === "ready" ? <DataTable rows={rows} getRowKey={(item) => item.submissionId} emptyState={<div className="report-empty"><strong>검토할 보고서가 없습니다.</strong><p>{mode === "legal" ? "적합 보고서가 생성되면 이곳에 자동 접수됩니다." : "광고 문구 검토를 시작하면 이곳에 표시됩니다."}</p></div>} columns={mode === "marketing" ? [
        { key: "title", header: "제품명", render: (item) => item.title },
        { key: "author", header: "담당자", render: (item) => item.authorName ?? "—" },
        { key: "category", header: "분류", render: (item) => item.category === "HEALTH_FUNCTIONAL_FOOD" ? "건강기능식품" : item.category === "CHILDREN_PREFERRED_FOOD" ? "어린이기호식품" : "일반식품" },
        { key: "stage", header: "심의 차수", render: (item) => item.version ? `${item.version}차 심의` : "심의 중" },
        { key: "decision", header: "AI 심의 결과", render: (item) => item.decision ? <Badge tone={item.decision === "SUITABLE" ? "success" : "danger"}>{decisionText[item.decision]}</Badge> : "—" },
        { key: "request", header: "법무 처리 상태", render: (item) => item.legalStatus === "PENDING" || item.legalStatus === "IN_REVIEW" || item.legalStatus === "OPINION_SENT" ? statusText[item.legalStatus] : "—" },
        { key: "sent", header: "요청일", render: (item) => item.legalStatus === "PENDING" || item.legalStatus === "IN_REVIEW" || item.legalStatus === "OPINION_SENT" ? item.sentAt.slice(0, 10) : "—" },
        { key: "view", header: "결과", render: (item) => <Link className="button button--secondary" to={withRouteContext(item.detailPath, searchParams.toString())}>결과 보기</Link> },
      ] : [
        { key: "title", header: "보고서", render: (item) => item.title },
        { key: "decision", header: "AI 심의 결과", render: (item) => item.decision ? <Badge tone={item.decision === "SUITABLE" ? "success" : "danger"}>{decisionText[item.decision]}</Badge> : "—" },
        { key: "status", header: "처리 상태", render: (item) => <Badge tone={item.status === "OPINION_SENT" ? "success" : item.status === "IN_REVIEW" ? "info" : "neutral"}>{statusText[item.status as InboxStatus]}</Badge> },
        { key: "reviewer", header: "담당자", render: (item) => item.reviewerName ?? "—" },
        { key: "sent", header: "접수일", render: (item) => item.sentAt.slice(0, 10) },
        { key: "decided", header: "의견 전송일", render: (item) => item.decidedAt?.slice(0, 10) ?? "—" },
        { key: "view", header: "", render: (item) => <Link className="button button--secondary" to={withRouteContext(item.detailPath, searchParams.toString())}>결과 보기</Link> },
      ]} /> : <div className="table-empty">조회 후 표시됩니다.</div>}
      {state.status === "ready" && filtered.length > 0 ? <div className="list-pagination"><Button variant="secondary" disabled={currentPage === 1} onClick={() => goPage(currentPage - 1)}>이전</Button><span>{currentPage} / {pageCount}</span><Button variant="secondary" disabled={currentPage >= pageCount} onClick={() => goPage(currentPage + 1)}>다음</Button></div> : null}
    </Card>
    <p className="field__hint">{mode === "legal" ? "검토 대기 → 검토 중 → 검토 의견 전송" : "AI 심의 결과: 적합 또는 부적합 · 적합 시 법무 검토 대기로 자동 접수"}</p>
  </div>;
}
