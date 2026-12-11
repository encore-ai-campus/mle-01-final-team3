import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { DataProvider, ReviewQuery } from "../types/api";
import type { LegalSubmissionListItem } from "../api/reviewFlowTypes";
import type { ReviewStatus, ReviewTask } from "../types/domain";
import { PageHeader } from "../components/layout/PageHeader";
import { Card } from "../components/ui/Card";
import { Button } from "../components/ui/Button";
import { DataTable } from "../components/ui/DataTable";
import { StateView } from "../components/ui/StateView";
import { withRouteContext } from "../utils/routeContext";
import type { DataState } from "../types/domain";
import { decidedInRange } from "../utils/decidedRange";

const decisionText = { SUITABLE: "적합", UNSUITABLE: "부적합" } as const;
type InboxStatus = "PENDING" | "IN_REVIEW" | "OPINION_SENT";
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
  closeType?: "ENDED" | "PUBLISHED" | "CANCELED" | null;
}

const categoryText: Record<string, string> = { HEALTH_FUNCTIONAL_FOOD: "건강기능식품", GENERAL_FOOD: "일반식품", CHILDREN_PREFERRED_FOOD: "어린이기호식품" };
const stageOptions = [
  { value: "V1", label: "1차 심의" }, { value: "V2", label: "2차 심의" }, { value: "V3", label: "3차 심의" },
  { value: "LEGAL", label: "법무 검토" }, { value: "PUBLISHED", label: "게시 완료" }, { value: "ENDED", label: "종료" }, { value: "CANCELED", label: "취소됨" },
];
const isSent = (row: InboxRow) => row.legalStatus === "PENDING" || row.legalStatus === "IN_REVIEW" || row.legalStatus === "OPINION_SENT";

/** 검토함 '검토 단계' 칸: 닫힌 건 → 법무로 간 건 → 심의 차수 순으로 정한다 */
function stageOf(row: InboxRow): { key: string; label: string; tone: string } {
  if (row.closeType === "PUBLISHED") return { key: "PUBLISHED", label: "게시 완료", tone: "done" };
  if (row.closeType === "ENDED") return { key: "ENDED", label: "종료", tone: "muted" };
  if (row.closeType === "CANCELED") return { key: "CANCELED", label: "취소됨", tone: "muted" };
  if (isSent(row)) return { key: "LEGAL", label: "법무 검토", tone: "legal" };
  if (row.version) return { key: `V${row.version}`, label: `${row.version}차 심의`, tone: row.version === 1 ? "first" : "recheck" };
  return { key: "RUNNING", label: "심의 중", tone: "muted" };
}

/** 적합인데 아직 법무로 보내지 않았고 닫히지 않은 건 */
const isRequestable = (row: InboxRow) => row.decision === "SUITABLE" && !isSent(row) && !row.closeType;

function PlaneIcon() {
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M22 2 11 13" /><path d="M22 2 15 22l-4-9-9-4 20-7z" /></svg>;
}

function SearchIcon() {
  return <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>;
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
    closeType: item.closeType ?? (item.status === "marketing-cancelled" ? "CANCELED" : null),
  };
}

export function ReviewInbox({ provider, mode }: { provider: DataProvider; mode: InboxMode }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const [state, setState] = useState<DataState<InboxRow[]>>({ status: "loading" });
  const [revision, setRevision] = useState(0);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const composingSearchRef = useRef(false);
  const reviewer = searchParams.get("reviewer") ?? undefined;
  // 의견 전송일 필터: TODAY·LAST_7_DAYS는 서버에도 넘기고, LAST_30_DAYS·RANGE(기간 선택)는 화면에서 거른다
  const decidedPeriodParam = searchParams.get("decidedPeriod") ?? "";
  const decidedPeriod = decidedPeriodParam === "TODAY" || decidedPeriodParam === "LAST_7_DAYS" ? decidedPeriodParam : null;
  const decidedFrom = searchParams.get("decidedFrom") ?? "";
  const decidedTo = searchParams.get("decidedTo") ?? "";
  const backendStatus = searchParams.get("status") as "PENDING" | "IN_REVIEW" | "OPINION_SENT" | null;
  const marketingStatus = searchParams.get("processingStatus") ?? undefined;
  const marketingJudgment = searchParams.get("aiJudgment");
  const assignee = searchParams.get("assignee") ?? undefined;
  const action = searchParams.get("action") as ReviewQuery["action"] ?? undefined;
  const category = searchParams.get("category") ?? "";
  const legalStage = searchParams.get("legalStage") ?? "";
  const stage = searchParams.get("stage") ?? "";
  const authorFilter = searchParams.get("author") ?? "";
  const requestableOnly = searchParams.get("requestable") === "true";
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
  useEffect(() => {
    if (!composingSearchRef.current && searchInputRef.current && searchInputRef.current.value !== query) {
      searchInputRef.current.value = query;
    }
  }, [query, mode]);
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
    const legalStageMatch = !legalStage || item.legalStatus === legalStage;
    const stageMatch = mode !== "marketing" || !stage || stageOf(item).key === stage;
    const authorMatch = mode !== "marketing" || !authorFilter || item.authorName === authorFilter;
    const requestMatch = mode !== "marketing" || !requestableOnly || isRequestable(item);
    const decidedMatch = mode !== "legal" || decidedInRange(item.decidedAt, decidedPeriodParam, decidedFrom, decidedTo);
    return textMatch && (!decision || item.decision === decision) && statusMatch && categoryMatch && legalStageMatch && stageMatch && authorMatch && requestMatch && decidedMatch;
  }), [state, query, decision, status, mode, category, legalStage, stage, authorFilter, requestableOnly, decidedPeriodParam, decidedFrom, decidedTo]);
  const authorOptions = useMemo(() => state.status !== "ready" ? [] : [...new Set(state.data.map((item) => item.authorName).filter((name): name is string => Boolean(name)))].sort((a, b) => a.localeCompare(b, "ko")), [state]);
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

  const searchField = (label: string) => <input ref={searchInputRef} aria-label={label} placeholder={label} defaultValue={query} onChange={(event) => { if (!composingSearchRef.current) update("q", event.target.value); }} onCompositionStart={() => { composingSearchRef.current = true; }} onCompositionEnd={(event) => { composingSearchRef.current = false; update("q", event.currentTarget.value); }} />;
  const pagination = state.status === "ready" && filtered.length > pageSize ? <div className="list-pagination"><Button variant="secondary" disabled={currentPage === 1} onClick={() => goPage(currentPage - 1)}>이전</Button><span>{currentPage} / {pageCount}</span><Button variant="secondary" disabled={currentPage >= pageCount} onClick={() => goPage(currentPage + 1)}>다음</Button></div> : null;

  if (mode === "marketing") return <div className="page-stack">
    <PageHeader title="검토함" description="심의 결과와 법무팀 검토 의견이 자동으로 저장됩니다." actions={<Link className="button" to="/checks/new">+ 새 검토</Link>} />
    {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : null}
    {state.status === "not-configured" ? <Link className="button button--secondary" to="/reviews?demo=true">데모 보고서 확인</Link> : null}
    <Card className="inbox-card">
      <h2 className="sr-only">보고서 목록</h2>
      <div className="inbox-toolbar">
        <label className="inbox-search"><SearchIcon />{searchField("제품명 검색")}</label>
        <select aria-label="분류" value={category} onChange={(event) => update("category", event.target.value)}><option value="">분류: 전체</option>{Object.entries(categoryText).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
        <select aria-label="검토 단계" value={stage} onChange={(event) => update("stage", event.target.value)}><option value="">검토 단계: 전체</option>{stageOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select>
        <select aria-label="작성자" value={authorFilter} onChange={(event) => update("author", event.target.value)}><option value="">작성자: 전체</option>{authorOptions.map((name) => <option key={name} value={name}>{name}</option>)}</select>
        <label className="inbox-check"><input type="checkbox" checked={requestableOnly} onChange={(event) => update("requestable", event.target.checked ? "true" : "")} />요청 전만 보기</label>
      </div>
      {state.status === "ready" ? <DataTable rows={rows} getRowKey={(item) => item.submissionId} emptyState={<div className="report-empty"><strong>검토할 보고서가 없습니다.</strong><p>광고 문구 검토를 시작하면 이곳에 표시됩니다.</p></div>} columns={[
        { key: "title", header: "제품명", render: (item) => <span className="inbox-title">{item.title}</span> },
        { key: "author", header: "작성자", render: (item) => item.authorName ?? "—" },
        { key: "category", header: "분류", render: (item) => <span className="inbox-muted">{categoryText[item.category ?? ""] ?? "일반식품"}</span> },
        { key: "stage", header: "검토 단계", render: (item) => { const current = stageOf(item); return <span className={`inbox-pill inbox-pill--${current.tone}`}>{current.label}</span>; } },
        { key: "request", header: "검토 요청", render: (item) => isSent(item) ? <span className="inbox-plane inbox-plane--sent" role="img" aria-label="검토 요청됨" title="법무팀에 검토를 요청했습니다"><PlaneIcon /></span> : isRequestable(item) ? <span className="inbox-plane" role="img" aria-label="요청 전" title="아직 검토를 요청하지 않았습니다"><PlaneIcon /></span> : <span className="inbox-muted">–</span> },
        { key: "sent", header: "요청일", render: (item) => isSent(item) ? <span className="inbox-date">{item.sentAt.slice(0, 10).replaceAll("-", ".")}</span> : <span className="inbox-muted">–</span> },
        { key: "view", header: "", render: (item) => <Link className="button button--secondary" to={withRouteContext(item.detailPath, searchParams.toString())}>결과 보기</Link> },
      ]} /> : <div className="table-empty">조회 후 표시됩니다.</div>}
      {pagination}
    </Card>
  </div>;

  const legalStatusPill = (value: string) => value === "OPINION_SENT" ? <span className="dashboard-pill dashboard-pill--dot dashboard-pill--success">검토 의견 전송</span>
    : value === "IN_REVIEW" ? <span className="dashboard-pill dashboard-pill--dot dashboard-pill--info">검토 중</span>
      : <span className="dashboard-pill dashboard-pill--dot dashboard-pill--muted">검토 대기</span>;
  const dot = (value?: string | null) => value ? <span className="inbox-date">{value.slice(0, 10).replaceAll("-", ".")}</span> : <span className="inbox-muted">–</span>;
  return <div className="page-stack">
    <PageHeader title="검토함" description="마케팅팀이 검토를 요청한 적합 보고서를 확인하고 검토 의견을 보냅니다." />
    {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : null}
    <Card className="inbox-card">
      <h2 className="sr-only">보고서 목록</h2>
      <div className="inbox-toolbar">
        <label className="inbox-search"><SearchIcon />{searchField("보고서명 또는 담당자 검색")}</label>
        <select aria-label="AI 판정" value={decision} onChange={(event) => update("decision", event.target.value)}><option value="">AI 판정: 전체</option><option value="SUITABLE">적합</option><option value="UNSUITABLE">부적합</option></select>
        <select aria-label="처리 상태" value={status} onChange={(event) => update("status", event.target.value)}><option value="">처리 상태: 전체</option>{[{ value: "PENDING", label: "검토 대기" }, { value: "IN_REVIEW", label: "검토 중" }, { value: "OPINION_SENT", label: "검토 의견 전송" }].map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select>
        <select aria-label="의견 전송일" value={decidedPeriodParam} onChange={(event) => { const next = new URLSearchParams(searchParams); if (event.target.value) next.set("decidedPeriod", event.target.value); else next.delete("decidedPeriod"); if (event.target.value !== "RANGE") { next.delete("decidedFrom"); next.delete("decidedTo"); } next.delete("page"); setSearchParams(next); }}><option value="">의견 전송일: 전체</option><option value="TODAY">오늘</option><option value="LAST_7_DAYS">최근 7일</option><option value="LAST_30_DAYS">최근 30일</option><option value="RANGE">기간 선택</option></select>
        {decidedPeriodParam === "RANGE" ? <span className="inbox-range"><input type="date" aria-label="의견 전송 시작일" value={decidedFrom} max={decidedTo || undefined} onChange={(event) => update("decidedFrom", event.target.value)} /><span aria-hidden="true">~</span><input type="date" aria-label="의견 전송 종료일" value={decidedTo} min={decidedFrom || undefined} onChange={(event) => update("decidedTo", event.target.value)} /></span> : null}
        <select aria-label="페이지당 표시수" value={pageSize} onChange={(event) => update("limit", event.target.value)}><option value="10">10개씩</option><option value="20">20개씩</option><option value="50">50개씩</option></select>
        <Button variant="secondary" onClick={load}>새로고침</Button>
      </div>
      {state.status === "ready" ? <DataTable rows={rows} getRowKey={(item) => item.submissionId} emptyState={<div className="report-empty"><strong>검토할 보고서가 없습니다.</strong><p>적합 보고서가 생성되면 이곳에 자동 접수됩니다.</p></div>} columns={[
        { key: "title", header: "보고서", render: (item) => <span className="inbox-title">{item.title}</span> },
        { key: "decision", header: "AI 판정", render: (item) => item.decision ? <span className={`dashboard-pill dashboard-pill--dot dashboard-pill--${item.decision === "SUITABLE" ? "success" : "danger"}`}>{decisionText[item.decision]}</span> : <span className="inbox-muted">–</span> },
        { key: "status", header: "처리 상태", render: (item) => legalStatusPill(String(item.status)) },
        { key: "reviewer", header: "담당자", render: (item) => item.reviewerName ?? <span className="inbox-muted">–</span> },
        { key: "sent", header: "접수일", render: (item) => dot(item.sentAt) },
        { key: "decided", header: "의견 전송일", render: (item) => dot(item.decidedAt) },
        { key: "view", header: "", render: (item) => <Link className="button button--secondary" to={withRouteContext(item.detailPath, searchParams.toString())}>결과 보기</Link> },
      ]} /> : <div className="table-empty">조회 후 표시됩니다.</div>}
      {pagination}
    </Card>
    <p className="inbox-footnote">보고서를 열면 ‘검토 대기’가 ‘검토 중’으로 바뀌고, 연 사람이 담당자가 됩니다.</p>
  </div>;
}
