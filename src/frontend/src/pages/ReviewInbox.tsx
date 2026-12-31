import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { PlaneIcon } from "../components/ui/PlaneIcon";
import { Link, useSearchParams } from "react-router-dom";
import type { DataProvider, ReviewQuery } from "../types/api";
import type { LegalSubmissionListItem, ReportVersions } from "../api/reviewFlowTypes";
import type { ReviewStatus, ReviewTask } from "../types/domain";
import { PageHeader } from "../components/layout/PageHeader";
import { Card } from "../components/ui/Card";
import { DataTable } from "../components/ui/DataTable";
import { Pagination } from "../components/ui/Pagination";
import { LegalCheckMark } from "../components/domain/LegalCheckMark";
import { VersionRows } from "../components/domain/VersionRows";
import { matchesSearch } from "../utils/hangulSearch";
import { Icon } from "../components/ui/Icon";
import { StateView } from "../components/ui/StateView";
import { SelectMenu } from "../components/ui/SelectMenu";
import { withRouteContext } from "../utils/routeContext";
import type { DataState } from "../types/domain";
import { decidedInRange } from "../utils/decidedRange";

const decisionText = { SUITABLE: "적합", UNSUITABLE: "부적합" } as const;
const PRELOAD_DELAY_MS = 200; // 검색어를 치는 동안에는 미리 받지 않는다
const PRELOAD_AT_ONCE = 2; // 다른 화면 요청이 밀리지 않게 한 번에 2건씩만
type InboxStatus = "PENDING" | "IN_REVIEW" | "OPINION_SENT";
type InboxMode = "marketing" | "legal";
interface InboxRow {
  submissionId: string;
  /** 실제 API 행에만 있다. 같은 검토 건을 묶고 버전 이력을 부를 때 쓴다 */
  reviewId?: string;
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
  /** 법무 검토함에서만 표시한다 */
  needsLegalCheck?: boolean;
  /** 걸린 사내 규칙 번호. 법무 검토함에서만 표시한다 */
  ruleCodes?: string[];
}

const categoryText: Record<string, string> = { HEALTH_FUNCTIONAL_FOOD: "건강기능식품", GENERAL_FOOD: "일반식품", CHILDREN_PREFERRED_FOOD: "어린이기호식품" };
/** 작성자 필터의 '내 보고서' (주소에는 assignee=ME로 남는다) */
const MY_REPORTS = "__ME__";
/** 마케팅 검토함 필터 주소 이름. [필터 초기화]가 모두 지운다 */
const MARKETING_FILTER_KEYS = ["search", "aiJudgment", "stage", "author", "assignee", "action", "legalStage", "category", "processingStatus"] as const;
/** 업무 현황 [할 일 바로가기]에서 넘어올 때 붙는 필터 이름 (드롭다운에 없어서 칩으로만 보인다) */
const actionChipText: Record<string, string> = { RUN_RA: "할 일: 부적합 수정 필요", PUBLISH: "할 일: 법무 의견 도착", RECHECK_SUGGESTION: "할 일: 추천 문구 재심의" };
const legalStageChipText: Record<string, string> = { PENDING: "법무 진행: 검토 대기", IN_REVIEW: "법무 진행: 검토 중", OPINION_SENT: "법무 진행: 의견 도착" };
const stageOptions = [
  // 1·2·3차는 제품명 옆 [이전 버전]으로 보므로 필터에서는 'AI 심의' 하나로 묶는다 (12/24). 예전 주소(stage=V1 등)도 그대로 거른다
  { value: "AI", label: "AI 심의" },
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

/** 마케팅 검토함 제품명 앞 색 점: 적합 초록, 부적합 빨강. 판정 전이면 그리지 않는다. 마우스를 올리면 판정 글자가 뜬다 */
function DecisionDot({ decision }: { decision?: InboxRow["decision"] }) {
  if (!decision) return null;
  const label = `AI 판정: ${decisionText[decision]}`;
  return <span className={`inbox-mark inbox-decision-dot inbox-decision-dot--${decision === "SUITABLE" ? "ok" : "bad"}`} role="img" aria-label={label} data-tip={label} />;
}

/** 마케팅 검토함 '진행 상태' 칸. 적합 보고서는 자동으로 법무에 가므로 '요청 전' 표시는 없다.
 * 닫힌 건(게시 완료·취소) → 의견 도착 → 법무 검토 중 순으로 정한다. 재심의를 누르면 법무 요청이 새로 생길 때까지 '–' */
function ProgressMark({ row }: { row: InboxRow }) {
  const mark = (className: string, label: string, title: string, icon: ReactNode) => <span className={`inbox-mark ${className}`} role="img" aria-label={label} data-tip={title}>{icon}</span>;
  if (row.closeType === "PUBLISHED") return mark("inbox-mark--done", "게시 완료", "게시 완료했습니다", <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="3.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5" /></svg>);
  if (row.closeType === "CANCELED") return mark("inbox-mark--canceled", "취소됨", "검토를 취소했습니다", <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="3.4" strokeLinecap="round" aria-hidden="true"><path d="M7 7l10 10M17 7 7 17" /></svg>);
  if (row.legalStatus === "OPINION_SENT") return mark("inbox-plane inbox-plane--sent", "의견 도착", "법무팀 의견이 도착했습니다", <PlaneIcon filled />);
  if (isSent(row)) return mark("inbox-plane inbox-plane--sent", "법무 검토 중", "법무팀이 검토하고 있습니다", <PlaneIcon />);
  return <span className="inbox-muted">–</span>;
}

function SearchIcon() {
  return <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>;
}

function fromApi(item: LegalSubmissionListItem): InboxRow {
  return {
    submissionId: item.submissionId, reviewId: item.reviewId, title: item.title ?? item.reviewId, decision: item.decision, version: item.version,
    status: item.legalStatus, reviewerName: item.reviewer?.name ?? null, authorName: null,
    sentAt: item.sentAt, decidedAt: item.decidedAt,
    detailPath: `/legal-submissions/${encodeURIComponent(item.submissionId)}`,
    needsLegalCheck: item.needsLegalCheck,
    ruleCodes: item.ruleCodes,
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
    reviewId: item.id, category: item.category, version: item.version, legalStatus: item.legalStatus,
    closeType: item.closeType ?? (item.status === "marketing-cancelled" ? "CANCELED" : null),
  };
}

/** 재심의로 같은 검토 건이 다시 접수되면 가장 최근 요청만 남긴다. 예전 요청은 화살표로 펼친 이전 버전에서 본다.
 * 거른 결과 안에서만 묶으므로, '검토 의견 전송'만 골라 보면 예전 요청도 그대로 나온다. */
function latestPerReview(rows: InboxRow[]): InboxRow[] {
  const latest = new Map<string, InboxRow>();
  for (const row of rows) {
    const known = row.reviewId ? latest.get(row.reviewId) : undefined;
    if (row.reviewId && (!known || (row.version ?? 0) > (known.version ?? 0))) latest.set(row.reviewId, row);
  }
  return rows.filter((row) => !row.reviewId || latest.get(row.reviewId) === row);
}

export function ReviewInbox({ provider, mode }: { provider: DataProvider; mode: InboxMode }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const [state, setState] = useState<DataState<InboxRow[]>>({ status: "loading" });
  const [revision, setRevision] = useState(0);
  const [openRows, setOpenRows] = useState<ReadonlySet<string>>(new Set());
  const versionCache = useRef(new Map<string, () => Promise<ReportVersions>>());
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
  const assignee = searchParams.get("assignee") ?? undefined;
  const action = searchParams.get("action") as ReviewQuery["action"] ?? undefined;
  const category = searchParams.get("category") ?? "";
  const legalStage = searchParams.get("legalStage") ?? "";
  const stage = searchParams.get("stage") ?? "";
  const authorFilter = searchParams.get("author") ?? "";
  const ruleFilter = searchParams.get("rule") ?? ""; // HIT(걸림)·NONE(안 걸림), 법무만
  const load = useCallback(() => { versionCache.current.clear(); setRevision((value) => value + 1); }, []);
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
          const response = await provider.listReviews({ view: "ALL", assignee, action, processingStatus: marketingStatus, cursor, limit: 100 }); // AI 판정은 탭 건수를 세려고 화면에서 거른다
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
  /** 화면 거르기는 입력칸 글자를 바로 쓰고, 주소(URL)는 글자가 완성됐을 때만 바꾼다 (12/24) */
  const [liveQuery, setLiveQuery] = useState(query);
  useEffect(() => {
    if (!composingSearchRef.current && searchInputRef.current && searchInputRef.current.value !== query) {
      searchInputRef.current.value = query;
      setLiveQuery(query);
    }
  }, [query, mode]);
  const selectedDecision = searchParams.get(mode === "marketing" ? "aiJudgment" : "decision") ?? "";
  // 법무로는 적합 보고서만 넘어오므로 법무 검토함에는 AI 판정 필터가 없다
  const decision = mode === "marketing" ? selectedDecision === "approved" ? "SUITABLE" : selectedDecision === "rejected" ? "UNSUITABLE" : "" : "";
  const selectedStatus = searchParams.get(mode === "marketing" ? "processingStatus" : "status") ?? "";
  const status = mode === "marketing" && selectedStatus.startsWith("legal-completed") ? "completed" : selectedStatus;
  const pageSize = 10; // 두 검토함 모두 10개씩, 아래 페이지 번호로 넘긴다 (12/24)
  const pageValue = Number(searchParams.get("page") ?? "1");
  const page = Number.isInteger(pageValue) && pageValue > 0 ? pageValue : 1;
  const withoutDecision = useMemo(() => state.status !== "ready" ? [] : latestPerReview(state.data.filter((item) => {
    const textMatch = !liveQuery.trim() || [item.title, mode === "marketing" ? item.authorName : item.reviewerName].some((value) => matchesSearch(value, liveQuery));
    const statusMatch = !status || item.status === status;
    const categoryMatch = !category || item.category === category;
    const legalStageMatch = !legalStage || item.legalStatus === legalStage;
    const stageKey = stageOf(item).key;
    const stageMatch = mode !== "marketing" || !stage || (stage === "AI" ? stageKey === "RUNNING" || /^V\d+$/.test(stageKey) : stageKey === stage);
    const authorMatch = mode !== "marketing" || !authorFilter || item.authorName === authorFilter;
    const decidedMatch = mode !== "legal" || decidedInRange(item.decidedAt, decidedPeriodParam, decidedFrom, decidedTo);
    const ruleMatch = mode !== "legal" || !ruleFilter || (ruleFilter === "HIT") === Boolean(item.ruleCodes?.length);
    return ruleMatch && textMatch && statusMatch && categoryMatch && legalStageMatch && stageMatch && authorMatch && decidedMatch;
  })), [state, liveQuery, status, mode, category, legalStage, stage, authorFilter, ruleFilter, decidedPeriodParam, decidedFrom, decidedTo]);
  const filtered = useMemo(() => decision ? withoutDecision.filter((item) => item.decision === decision) : withoutDecision, [withoutDecision, decision]);
  /** AI 판정 건수 탭 (12/24): 다른 필터는 걸린 채로 판정별로 센다 */
  const decisionTabs = [
    { value: "", label: "전체", count: withoutDecision.length },
    { value: "approved", label: "적합", count: withoutDecision.filter((item) => item.decision === "SUITABLE").length },
    { value: "rejected", label: "부적합", count: withoutDecision.filter((item) => item.decision === "UNSUITABLE").length },
  ];
  const authorOptions = useMemo(() => state.status !== "ready" ? [] : [...new Set(state.data.map((item) => item.authorName).filter((name): name is string => Boolean(name)))].sort((a, b) => a.localeCompare(b, "ko")), [state]);
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  const currentPage = Math.min(page, pageCount);
  const rows = useMemo(() => filtered.slice((currentPage - 1) * pageSize, currentPage * pageSize), [filtered, currentPage, pageSize]);
  const update = (key: string, value: string) => {
    const next = new URLSearchParams(searchParams);
    const actualKey = mode === "marketing" ? key === "q" ? "search" : key === "decision" ? "aiJudgment" : key === "status" ? "processingStatus" : key : key;
    const actualValue = mode === "marketing" && key === "decision" ? value === "SUITABLE" ? "approved" : value === "UNSUITABLE" ? "rejected" : "" : value;
    if (actualValue) next.set(actualKey, actualValue); else next.delete(actualKey);
    next.delete("page");
    setSearchParams(next);
  };
  /** 주소 필터 여러 개를 한 번에 바꾼다. null이면 지운다 */
  const setParams = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(searchParams);
    for (const [key, value] of Object.entries(changes)) { if (value) next.set(key, value); else next.delete(key); }
    next.delete("page");
    setSearchParams(next);
  };
  /** 적용된 필터 칩 (12/24): 업무 현황에서 넘어온 숨은 필터도 보이고 하나씩 풀 수 있게 */
  type FilterChip = { label: string; clear: Record<string, null> };
  const chipCandidates: (FilterChip | null)[] = mode !== "marketing" ? [] : [
    stage ? { label: `검토 단계: ${stageOptions.find((option) => option.value === stage)?.label ?? stage}`, clear: { stage: null } } : null,
    assignee === "ME" ? { label: "작성자: 내 보고서", clear: { assignee: null } } : null,
    authorFilter ? { label: `작성자: ${authorFilter}`, clear: { author: null } } : null,
    action ? { label: actionChipText[action] ?? `할 일: ${action}`, clear: { action: null } } : null,
    legalStage ? { label: legalStageChipText[legalStage] ?? `법무 진행: ${legalStage}`, clear: { legalStage: null } } : null,
    category ? { label: `분류: ${categoryText[category] ?? category}`, clear: { category: null } } : null,
  ];
  const marketingChips = chipCandidates.filter((chip): chip is FilterChip => chip !== null);
  const goPage = (nextPage: number) => {
    const next = new URLSearchParams(searchParams);
    next.set("page", String(nextPage));
    setSearchParams(next);
  };

  /** 이력은 한 번만 받고 그 뒤로는 받아 둔 것을 쓴다 (실패하면 다음에 다시 받는다) */
  const versionLoader = useCallback((item: InboxRow) => {
    const key = `${item.submissionId}:${item.version}`;
    const known = versionCache.current.get(key);
    if (known) return known;
    let result: Promise<ReportVersions> | null = null;
    const loader = () => {
      if (!result) {
        const flow = provider.reviewFlow!;
        result = mode === "legal" ? flow.getSubmissionVersions(item.submissionId) : flow.getReviewVersions(item.reviewId!);
        result.catch(() => { result = null; });
      }
      return result;
    };
    versionCache.current.set(key, loader);
    return loader;
  }, [provider, mode]);
  const olderCount = useCallback((item: InboxRow) => provider.reviewFlow && item.reviewId && item.version && item.version > 1 ? item.version - 1 : 0, [provider]);
  // 화살표를 누르면 바로 펼쳐지도록 지금 페이지의 이력을 뒤에서 미리 받는다. 실패하면 조용히 넘기고 펼칠 때 다시 받는다
  useEffect(() => {
    let active = true;
    const waiting = rows.filter((item) => olderCount(item) > 0);
    const work = async () => {
      for (let item = waiting.shift(); active && item; item = waiting.shift()) {
        try { await versionLoader(item)(); } catch { /* 펼칠 때 다시 받는다 */ }
      }
    };
    const timer = window.setTimeout(() => { for (let i = 0; i < PRELOAD_AT_ONCE; i += 1) void work(); }, PRELOAD_DELAY_MS);
    return () => { active = false; window.clearTimeout(timer); };
  }, [rows, olderCount, versionLoader]);
  const versionToggle = (item: InboxRow) => {
    const count = olderCount(item);
    if (!count) return null;
    const label = `이전 버전 ${count}건`;
    return <button type="button" className="version-toggle" aria-label={`${item.title} ${label}`} title={label} aria-expanded={openRows.has(item.submissionId)} onClick={() => setOpenRows((current) => { const next = new Set(current); if (!next.delete(item.submissionId)) next.add(item.submissionId); return next; })}><Icon name="chevronDown" size={20} /></button>;
  };
  const versionRows = (item: InboxRow) => olderCount(item) && openRows.has(item.submissionId)
    ? <VersionRows currentVersion={item.version!} load={versionLoader(item)} showCheckMark={mode === "legal"} linkTo={(version) => withRouteContext(`${item.detailPath}?version=${version}`, searchParams.toString())}
      columnCount={mode === "legal" ? 6 : 7} dateColumn={mode === "legal" ? 3 : 5} /> : null; // 날짜는 접수일(법무)·요청일(마케팅) 칸 아래

  const searchField = (label: string) => <input ref={searchInputRef} aria-label={label} placeholder={label} defaultValue={query} onChange={(event) => { setLiveQuery(event.target.value); if (!composingSearchRef.current) update("q", event.target.value); }} onCompositionStart={() => { composingSearchRef.current = true; }} onCompositionEnd={(event) => { composingSearchRef.current = false; setLiveQuery(event.currentTarget.value); update("q", event.currentTarget.value); }} />;
  const pagination = state.status === "ready" && filtered.length > pageSize ? <Pagination current={currentPage} count={pageCount} onChange={goPage} /> : null;

  if (mode === "marketing") return <div className="page-stack">
    <PageHeader title="검토함" description="심의 결과와 법무팀 검토 의견이 자동으로 저장됩니다." actions={<Link className="button" to="/checks/new">+ 새 검토</Link>} />
    {state.status === "not-configured" ? <Link className="button button--secondary" to="/reviews?demo=true">데모 보고서 확인</Link> : null}
    <Card className="inbox-card">
      <h2 className="sr-only">보고서 목록</h2>
      <div className="inbox-toolbar">
        <div className="inbox-tabs" role="group" aria-label="AI 판정">{decisionTabs.map((tab) => <button key={tab.label} type="button" aria-pressed={(selectedDecision === "approved" || selectedDecision === "rejected" ? selectedDecision : "") === tab.value} onClick={() => setParams({ aiJudgment: tab.value || null })}>{tab.label}<span className="inbox-tabs__count">{state.status === "ready" ? tab.count : "–"}</span></button>)}</div>
        <label className="inbox-search"><SearchIcon />{searchField("제품명 검색")}</label>
        <SelectMenu label="검토 단계" value={stage} onChange={(value) => update("stage", value)} options={[{ value: "", label: "검토 단계: 전체" }, ...stageOptions]} />
        <SelectMenu label="작성자" value={assignee === "ME" ? MY_REPORTS : authorFilter} onChange={(value) => setParams(value === MY_REPORTS ? { assignee: "ME", author: null } : { assignee: null, author: value || null })} options={[{ value: "", label: "작성자: 전체" }, { value: MY_REPORTS, label: "내 보고서" }, ...authorOptions.map((name) => ({ value: name, label: name }))]} />
      </div>
      {marketingChips.length ? <div className="filter-chips" role="group" aria-label="적용된 필터">
        <span className="filter-chips__label">적용된 필터</span>
        {marketingChips.map((chip) => <button key={chip.label} type="button" className="filter-chip" aria-label={`${chip.label} 필터 해제`} onClick={() => setParams(chip.clear)}>{chip.label}<span aria-hidden="true">×</span></button>)}
        <button type="button" className="filter-chips__reset" onClick={() => setParams(Object.fromEntries(MARKETING_FILTER_KEYS.map((key) => [key, null])))}>필터 초기화</button>
      </div> : null}
      {state.status === "ready" ? <DataTable rows={rows} getRowKey={(item) => item.submissionId} renderExpandedRows={versionRows} emptyState={<div className="report-empty"><strong>검토할 보고서가 없습니다.</strong><p>광고 문구 검토를 시작하면 이곳에 표시됩니다.</p></div>} columns={[
        { key: "title", header: "제품명", render: (item) => <span className="inbox-title"><DecisionDot decision={item.decision} />{item.title}{versionToggle(item)}</span> },
        { key: "author", header: "작성자", render: (item) => item.authorName ?? "—" },
        { key: "category", header: "분류", render: (item) => <span className="inbox-muted">{categoryText[item.category ?? ""] ?? "일반식품"}</span> },
        { key: "stage", header: "검토 단계", render: (item) => { const current = stageOf(item); return <span className={`inbox-pill inbox-pill--${current.tone}`}>{current.label}</span>; } },
        { key: "request", header: "진행 상태", render: (item) => <ProgressMark row={item} /> },
        { key: "sent", header: "요청일", render: (item) => isSent(item) ? <span className="inbox-date">{item.sentAt.slice(0, 10).replaceAll("-", ".")}</span> : <span className="inbox-muted">–</span> },
        { key: "view", header: "", render: (item) => <Link className="button button--secondary dashboard-open" to={withRouteContext(item.detailPath, searchParams.toString())}>결과 보기</Link> },
      ]} /> : <StateView state={state} onRetry={load} />}
      {pagination}
    </Card>
  </div>;

  const legalStatusPill = (value: string) => value === "OPINION_SENT" ? <span className="dashboard-pill dashboard-pill--dot dashboard-pill--success">검토 의견 전송</span>
    : value === "IN_REVIEW" ? <span className="dashboard-pill dashboard-pill--dot dashboard-pill--info">검토 중</span>
      : <span className="dashboard-pill dashboard-pill--dot dashboard-pill--muted">검토 대기</span>;
  const dot = (value?: string | null) => value ? <span className="inbox-date">{value.slice(0, 10).replaceAll("-", ".")}</span> : <span className="inbox-muted">–</span>;
  return <div className="page-stack">
    <PageHeader title="검토함" description="마케팅팀이 검토를 요청한 적합 보고서를 확인하고 검토 의견을 보냅니다." />
    <Card className="inbox-card">
      <h2 className="sr-only">보고서 목록</h2>
      <div className="inbox-toolbar">
        <label className="inbox-search"><SearchIcon />{searchField("보고서명 또는 담당자 검색")}</label>
        <SelectMenu label="처리 상태" value={status} onChange={(value) => update("status", value)} options={[{ value: "", label: "처리 상태: 전체" }, { value: "PENDING", label: "검토 대기" }, { value: "IN_REVIEW", label: "검토 중" }, { value: "OPINION_SENT", label: "검토 의견 전송" }]} />
        <SelectMenu label="사내 규칙" value={ruleFilter} onChange={(value) => update("rule", value)} options={[{ value: "", label: "사내 규칙: 전체" }, { value: "HIT", label: "걸린 건" }, { value: "NONE", label: "안 걸린 건" }]} />
        <SelectMenu label="의견 전송일" value={decidedPeriodParam} onChange={(value) => { const next = new URLSearchParams(searchParams); if (value) next.set("decidedPeriod", value); else next.delete("decidedPeriod"); if (value !== "RANGE") { next.delete("decidedFrom"); next.delete("decidedTo"); } next.delete("page"); setSearchParams(next); }} options={[{ value: "", label: "의견 전송일: 전체" }, { value: "TODAY", label: "오늘" }, { value: "LAST_7_DAYS", label: "최근 7일" }, { value: "LAST_30_DAYS", label: "최근 30일" }, { value: "RANGE", label: "기간 선택" }]} />
        {decidedPeriodParam === "RANGE" ? <span className="inbox-range"><input type="date" aria-label="의견 전송 시작일" value={decidedFrom} max={decidedTo || undefined} onChange={(event) => update("decidedFrom", event.target.value)} /><span aria-hidden="true">~</span><input type="date" aria-label="의견 전송 종료일" value={decidedTo} min={decidedFrom || undefined} onChange={(event) => update("decidedTo", event.target.value)} /></span> : null}
      </div>
      {state.status === "ready" ? <DataTable rows={rows} getRowKey={(item) => item.submissionId} renderExpandedRows={versionRows} emptyState={<div className="report-empty"><strong>검토할 보고서가 없습니다.</strong><p>적합 보고서가 생성되면 이곳에 자동 접수됩니다.</p></div>} columns={[
        // 사내 규칙은 걸린 건이 드물어 칸 대신 제목 옆 뱃지로 (마우스를 올리면 설명)
        { key: "title", header: "보고서", render: (item) => <span className="inbox-title">{item.title}{item.needsLegalCheck ? <LegalCheckMark iconOnly /> : null}{item.ruleCodes?.map((code) => <span key={code} className="inbox-mark rule-code rule-code--inline" role="img" aria-label={`사내 규칙 ${code}`} data-tip={`사내 규칙 ${code}에 걸린 건입니다. 같은 지적을 빨리 처리할 수 있습니다.`}>{code}</span>)}{versionToggle(item)}</span> },
        { key: "status", header: "처리 상태", headerTip: "보고서를 열면 ‘검토 대기’가 ‘검토 중’으로 바뀌고, 연 사람이 담당자가 됩니다.", render: (item) => legalStatusPill(String(item.status)) },
        { key: "reviewer", header: "담당자", render: (item) => item.reviewerName ?? <span className="inbox-muted">–</span> },
        { key: "sent", header: "접수일", render: (item) => dot(item.sentAt) },
        { key: "decided", header: "의견 전송일", render: (item) => dot(item.decidedAt) },
        { key: "view", header: "", render: (item) => <Link className="button button--secondary dashboard-open" to={withRouteContext(item.detailPath, searchParams.toString())}>결과 보기</Link> },
      ]} /> : <StateView state={state} onRetry={load} />}
      {pagination}
    </Card>
    {rows.some((row) => row.needsLegalCheck) ? <p className="inbox-footnote inbox-footnote--check"><LegalCheckMark />: AI 판정과 근거가 맞지 않을 수 있어 확인이 필요한 건입니다.</p> : null}
  </div>;
}
