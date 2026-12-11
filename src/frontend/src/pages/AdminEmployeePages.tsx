import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import type { AdminActivity, AdminRole, AdminStatus, AdminUser, AdminUsersApi } from "../api/adminUsersApi";
import { toApiError } from "../api/errors";
import { PageHeader } from "../components/layout/PageHeader";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable } from "../components/ui/DataTable";
import { Dialog } from "../components/ui/Dialog";
import { withRouteContext } from "../utils/routeContext";
import { Icon } from "../components/ui/Icon";
import { useReviewToast } from "../components/ui/reviewToastContext";

const roles: AdminRole[] = ["MARKETING", "LEGAL", "ADMIN"];
const statuses: AdminStatus[] = ["ACTIVE", "INACTIVE"];
const roleLabel: Record<AdminRole, string> = { MARKETING: "마케팅 담당자", LEGAL: "법무 담당자", ADMIN: "관리자" };
const statusLabel: Record<AdminStatus, string> = { ACTIVE: "활성", INACTIVE: "비활성" };
const operationLabel: Record<string, string> = { LOGIN: "로그인", LOGOUT: "로그아웃", REVIEW_REQUESTED: "AI 심의 요청", RA_RECHECK_REQUESTED: "AI 추천 요청", SUGGESTION_RECHECKED: "재심의 요청", SUGGESTION_DISMISSED: "추천 문구 거절", RUN_RETRIED: "심의 재시도", LEGAL_SENT: "검토 요청", REPORT_VIEWED: "보고서 확인", LEGAL_OPINION_SENT: "검토 의견 전송", REVIEW_CLOSED: "심의 종료", USER_CREATED: "사용자 등록", USER_UPDATED: "사용자 수정", WORK_HANDED_OVER: "업무 인계", USER_DELETED: "사용자 삭제" };
const errorText = (error: unknown) => toApiError(error).message;
/** 2026-12-11T14:23:00+09:00 → 2026.12.11 14:23 (시안 날짜 형식) */
const dotDateTime = (value?: string | null) => value ? value.slice(0, 16).replace("T", " ").replace(/-/g, ".") : "–";
const StatusDot = ({ status }: { status: AdminStatus }) => <span className={`admin-status admin-status--${status === "ACTIVE" ? "on" : "off"}`}>{statusLabel[status]}</span>;
const RoleTag = ({ role }: { role: AdminRole }) => <span className="admin-role-tag">{roleLabel[role]}</span>;
/** 시안의 라디오 칩(역할·계정 상태 고르기) */
function ChoiceChips<T extends string>({ legend, name, options, value, onChange, label }: { legend: string; name: string; options: T[]; value: T; onChange: (value: T) => void; label: (value: T) => string }) {
  return <fieldset className="admin-choice"><legend>{legend}</legend><div>{options.map((item) => <label key={item} className={value === item ? "is-checked" : undefined}><input type="radio" name={name} checked={value === item} onChange={() => onChange(item)} />{label(item)}</label>)}</div></fieldset>;
}

type PendingAction = { kind: "delete" } | { kind: "update"; role: AdminRole; status: AdminStatus };
type Handover = { user: AdminUser; action: PendingAction; openReviews: number; inReviewSubmissions: number };
/** 409 HANDOVER_REQUIRED면 넘길 건수를 돌려준다. 아니면 null. */
function handoverCounts(cause: unknown): { openReviews: number; inReviewSubmissions: number } | null {
  const error = toApiError(cause);
  if (error.code !== "HANDOVER_REQUIRED") return null;
  const wrapper = error.details as { details?: { openReviews?: unknown; inReviewSubmissions?: unknown } } | undefined;
  const counts = wrapper?.details ?? {};
  return { openReviews: typeof counts.openReviews === "number" ? counts.openReviews : 0, inReviewSubmissions: typeof counts.inReviewSubmissions === "number" ? counts.inReviewSubmissions : 0 };
}
const actionVerb = (action: PendingAction, user: AdminUser) => action.kind === "delete" ? "삭제" : action.status === "INACTIVE" && user.status === "ACTIVE" ? "비활성화" : "역할 변경";

export function AdminEmployeesPage({ api }: { api: AdminUsersApi }) {
  const { search: routeSearch } = useLocation();
  const [query, setQuery] = useState("");
  const [applied, setApplied] = useState("");
  const [roleFilter, setRoleFilter] = useState<AdminRole | "">("");
  const [statusFilter, setStatusFilter] = useState<AdminStatus | "">("");
  const [createOpen, setCreateOpen] = useState(false);
  const [editUser, setEditUser] = useState<AdminUser | null>(null);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [temporaryPassword, setTemporaryPassword] = useState("");
  const [role, setRole] = useState<AdminRole>("MARKETING");
  const [status, setStatus] = useState<AdminStatus>("ACTIVE");
  const [saving, setSaving] = useState(false);
  const { showToast } = useReviewToast();
  const [handover, setHandover] = useState<Handover | null>(null);
  const [handoverTargets, setHandoverTargets] = useState<AdminUser[]>([]);
  const [toUserId, setToUserId] = useState("");
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async (nextCursor?: string) => {
    setLoading(true); setError(null);
    try {
      const result = await api.list({ q: applied || undefined, role: roleFilter || undefined, status: statusFilter || undefined, cursor: nextCursor });
      setUsers((previous) => nextCursor ? [...previous, ...result.items] : result.items);
      setCursor(result.nextCursor);
    } catch (cause) { setError(errorText(cause)); }
    finally { setLoading(false); }
  }, [api, applied, roleFilter, statusFilter]);
  useEffect(() => { void load(); }, [load]);
  const saveCreate = async (event: FormEvent) => {
    event.preventDefault(); setSaving(true); setError(null);
    try {
      await api.create({ name: name.trim(), email: email.trim(), role, temporaryPassword });
      setCreateOpen(false); setName(""); setEmail(""); setTemporaryPassword(""); showToast("success", "사용자를 등록했습니다.");
      await load();
    } catch (cause) { setError(errorText(cause)); }
    finally { setSaving(false); }
  };
  /** 수정·삭제 실행. 넘길 일이 있으면(409) 업무 인계 팝업을 띄우고 멈춘다. */
  const runAction = async (user: AdminUser, action: PendingAction) => {
    if (action.kind === "delete") await api.delete(user.userId);
    else await api.update(user.userId, { role: action.role, status: action.status });
  };
  const doneMessage = (action: PendingAction) => action.kind === "delete" ? "사용자를 삭제했습니다." : "사용자 정보를 수정했습니다.";
  const attempt = async (user: AdminUser, action: PendingAction) => {
    setSaving(true); setError(null);
    try {
      await runAction(user, action);
      setEditUser(null); showToast("success", doneMessage(action)); await load();
    } catch (cause) {
      const counts = handoverCounts(cause);
      if (counts) { setEditUser(null); setToUserId(""); setHandover({ user, action, ...counts }); }
      else setError(errorText(cause));
    } finally { setSaving(false); }
  };
  const saveEdit = (event: FormEvent) => { event.preventDefault(); if (editUser) void attempt(editUser, { kind: "update", role, status }); };
  const deleteEdit = () => {
    if (!editUser || !window.confirm(`${editUser.name} (${editUser.email}) 계정을 영구 삭제하시겠습니까? 삭제 후 복구할 수 없습니다.`)) return;
    void attempt(editUser, { kind: "delete" });
  };
  useEffect(() => {
    if (!handover || handover.openReviews === 0) return;
    let active = true;
    void api.list({ role: "MARKETING", status: "ACTIVE", limit: 100 }).then((result) => {
      if (!active) return;
      const targets = result.items.filter((item) => item.userId !== handover.user.userId);
      setHandoverTargets(targets); setToUserId((current) => current || targets[0]?.userId || "");
    }).catch((cause) => { if (active) setError(errorText(cause)); });
    return () => { active = false; };
  }, [api, handover]);
  const confirmHandover = async () => {
    if (!handover) return;
    setSaving(true); setError(null);
    try {
      await api.handover(handover.user.userId, handover.openReviews > 0 ? toUserId : undefined);
      await runAction(handover.user, handover.action);
      setHandover(null); showToast("success", handover.action.kind === "delete" ? "업무를 넘기고 사용자를 삭제했습니다." : "업무를 넘기고 사용자 정보를 수정했습니다."); await load();
    } catch (cause) { setError(errorText(cause)); }
    finally { setSaving(false); }
  };
  return <div className="page-stack">
    <PageHeader title="사용자·권한 관리" description="사용자를 등록하고 역할별 권한을 관리합니다." actions={<Button onClick={() => { setError(null); setCreateOpen(true); }}>+ 사용자 등록</Button>} />
    {error && !createOpen && !editUser && !handover ? <div role="alert" className="banner--bad">{error}</div> : null}
    <Card className="inbox-card">
      <form className="inbox-toolbar" onSubmit={(event) => { event.preventDefault(); setApplied(query.trim()); if (query.trim() === applied) void load(); }}>
        <label className="inbox-search"><Icon name="search" size={15} /><input id="admin-user-search" aria-label="이름·이메일 검색" value={query} onChange={(event) => setQuery(event.target.value)} onBlur={() => setApplied(query.trim())} placeholder="이름·이메일 검색" /></label>
        <select aria-label="역할 필터" value={roleFilter} onChange={(event) => setRoleFilter(event.target.value as AdminRole | "")}><option value="">역할: 전체</option>{roles.map((item) => <option key={item} value={item}>{roleLabel[item]}</option>)}</select>
        <select aria-label="상태 필터" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as AdminStatus | "")}><option value="">상태: 전체</option>{statuses.map((item) => <option key={item} value={item}>{statusLabel[item]}</option>)}</select>
        <button type="submit" className="sr-only">검색</button>
      </form>
      <DataTable rows={users} getRowKey={(row) => row.userId} emptyState={loading ? "불러오는 중" : <div className="report-empty"><strong>조건에 맞는 사용자가 없습니다.</strong><p>검색어나 필터를 바꿔 보세요.</p></div>} columns={[
        { key: "name", header: "이름", render: (row) => <Link className="admin-name-link" to={withRouteContext(`/employees/${encodeURIComponent(row.userId)}`, routeSearch)}>{row.name}</Link> },
        { key: "email", header: "이메일", render: (row) => <span className="inbox-muted">{row.email}</span> },
        { key: "role", header: "역할", render: (row) => <RoleTag role={row.role} /> },
        { key: "status", header: "상태", render: (row) => <StatusDot status={row.status} /> },
        { key: "lastLoginAt", header: "최근 로그인", render: (row) => <span className="inbox-date">{dotDateTime(row.lastLoginAt)}</span> },
        { key: "edit", header: "", render: (row) => <Button variant="secondary" onClick={() => { setEditUser(row); setRole(row.role); setStatus(row.status); setError(null); }}>수정</Button> },
      ]} />
      {cursor ? <div className="list-pagination"><Button variant="secondary" onClick={() => { void load(cursor); }}>더 보기</Button></div> : null}
    </Card>
    <Dialog open={createOpen} title="사용자 등록" description="등록한 사용자는 역할에 맞는 화면으로 로그인됩니다." onClose={() => { if (!saving) { setCreateOpen(false); setError(null); } }}>
      <form className="admin-dialog-form" onSubmit={(event) => { void saveCreate(event); }}>
        <div className="field"><label htmlFor="admin-new-name">이름</label><input id="admin-new-name" required value={name} onChange={(event) => setName(event.target.value)} placeholder="이름" /></div>
        <div className="field"><label htmlFor="admin-new-email">이메일 (아이디)</label><input id="admin-new-email" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@company.com" /></div>
        <div className="field"><label htmlFor="admin-new-password">임시 비밀번호</label><input id="admin-new-password" type="password" required minLength={8} value={temporaryPassword} onChange={(event) => setTemporaryPassword(event.target.value)} placeholder="8자 이상, 영문·숫자 포함" /></div>
        <div className="note">임시 비밀번호입니다. 담당자에게 전달할 때 <b>첫 로그인 후 반드시 비밀번호를 바꾸도록</b> 안내해 주세요. 첫 로그인 때 비밀번호 변경 알림도 자동으로 보내집니다.</div>
        <ChoiceChips legend="역할" name="new-role" options={roles} value={role} onChange={setRole} label={(item) => roleLabel[item]} />
        {error ? <p role="alert" className="field__error">{error}</p> : null}
        <div className="actions"><Button variant="secondary" type="button" onClick={() => { setCreateOpen(false); setError(null); }}>취소</Button><Button type="submit" disabled={saving}>{saving ? "등록 중…" : "등록"}</Button></div>
      </form>
    </Dialog>
    <Dialog open={editUser !== null} title="사용자 정보 수정" description="역할과 계정 상태를 바꿀 수 있습니다." onClose={() => { if (!saving) { setEditUser(null); setError(null); } }}>
      {editUser ? <div className="marketing-dialog-summary"><b>{editUser.name}</b><span>{editUser.email}</span></div> : null}
      <form className="admin-dialog-form" onSubmit={saveEdit}>
        <ChoiceChips legend="역할" name="edit-role" options={roles} value={role} onChange={setRole} label={(item) => roleLabel[item]} />
        <ChoiceChips legend="계정 상태" name="edit-status" options={statuses} value={status} onChange={setStatus} label={(item) => statusLabel[item]} />
        <p className="field__hint">퇴사자는 개인정보 보호를 위해 계정을 삭제해 주세요. 비활성화는 휴직처럼 잠시 로그인을 막을 때만 씁니다.</p>
        {error ? <p role="alert" className="field__error">{error}</p> : null}
        <div className="actions actions--spread"><Button variant="danger" type="button" className="admin-delete-link" disabled={saving} onClick={deleteEdit}>계정 삭제</Button><div className="actions__group"><Button variant="secondary" type="button" disabled={saving} onClick={() => { setEditUser(null); setError(null); }}>취소</Button><Button type="submit" disabled={saving}>{saving ? "저장 중…" : "저장"}</Button></div></div>
      </form>
    </Dialog>
    {handover ? (() => {
      const verb = actionVerb(handover.action, handover.user);
      const legal = handover.openReviews === 0;
      const danger = handover.action.kind === "delete";
      return <Dialog open title={legal ? "검토 중인 보고서가 있어요" : "업무 인계가 필요해요"} description={legal ? `계정을 ${verb}하기 전에 아래 내용을 확인해 주세요.` : `${verb}하기 전에 진행 중인 일을 다른 담당자에게 넘겨 주세요.`} onClose={() => { if (!saving) { setHandover(null); setError(null); } }}>
        <div className="admin-dialog-form">
          <div className="marketing-dialog-summary admin-handover-summary"><span><b>{handover.user.name}</b> <span className="inbox-muted">{handover.user.email}</span></span><strong>{legal ? `검토 중 ${handover.inReviewSubmissions}건` : `진행 중 ${handover.openReviews}건`}</strong></div>
          {legal ? null : <div className="field"><label htmlFor="admin-handover-to">받을 담당자</label><select id="admin-handover-to" value={toUserId} onChange={(event) => setToUserId(event.target.value)}>{handoverTargets.length === 0 ? <option value="">받을 수 있는 담당자가 없습니다</option> : handoverTargets.map((item) => <option key={item.userId} value={item.userId}>{item.name} ({item.email})</option>)}</select><span className="field__hint">활성 상태인 마케팅 담당자만 고를 수 있습니다.</span></div>}
          {handover.inReviewSubmissions > 0 ? <div className="note admin-handover-note"><Icon name="info" size={16} /><span>검토 중인 {handover.inReviewSubmissions}건은 <b>‘검토 대기’로 돌아갑니다.</b> 다른 법무 담당자들에게 알림이 가고, 먼저 연 사람이 이어서 검토합니다.</span></div> : null}
          {error ? <p role="alert" className="field__error">{error}</p> : null}
          <div className="actions"><Button variant="secondary" type="button" disabled={saving} onClick={() => { setHandover(null); setError(null); }}>취소</Button><Button variant={danger ? "danger" : "primary"} type="button" disabled={saving || (!legal && !toUserId)} onClick={() => { void confirmHandover(); }}>{saving ? "처리 중…" : `${legal ? "되돌리고" : "인계 후"} ${verb}`}</Button></div>
        </div>
      </Dialog>;
    })() : null}
  </div>;
}

export function AdminEmployeeFormPage({ api }: { api: AdminUsersApi }) {
  const navigate = useNavigate();
  const { search } = useLocation();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<AdminRole>("MARKETING");
  const [temporaryPassword, setTemporaryPassword] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (event: FormEvent) => {
    event.preventDefault(); setPending(true); setError(null);
    try {
      const created = await api.create({ name: name.trim(), email: email.trim(), role, temporaryPassword });
      navigate(withRouteContext(`/employees/${encodeURIComponent(created.userId)}`, search));
    } catch (cause) { setError(errorText(cause)); }
    finally { setPending(false); }
  };
  return <div className="page-stack"><PageHeader title="사용자 등록" description="등록한 사용자는 역할에 맞는 화면으로 로그인됩니다." actions={<Link className="button button--secondary" to={withRouteContext("/employees", search)}>직원 목록</Link>} />
    <Card><form onSubmit={(event) => { void submit(event); }} className="employee-form">
      <label className="field">이름 <input aria-label="이름" required value={name} onChange={(event) => setName(event.target.value)} /></label>
      <label className="field">이메일 <input aria-label="이메일" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
      <label className="field">역할 <select aria-label="역할" value={role} onChange={(event) => setRole(event.target.value as AdminRole)}>{roles.map((item) => <option key={item} value={item}>{roleLabel[item]}</option>)}</select></label>
      <label className="field">임시 비밀번호 <input aria-label="임시 비밀번호" type="password" required minLength={8} value={temporaryPassword} onChange={(event) => setTemporaryPassword(event.target.value)} /></label>
      {error ? <div role="alert" className="inline-error">{error}</div> : null}<Button type="submit" disabled={pending}>{pending ? "등록 중" : "직원 등록"}</Button>
    </form></Card></div>;
}

export function AdminEmployeeDetailPage({ api }: { api: AdminUsersApi }) {
  const { employeeId = "" } = useParams();
  const navigate = useNavigate();
  const { search } = useLocation();
  const [current, setCurrent] = useState<AdminUser | null>(null);
  const [activity, setActivity] = useState<AdminActivity[]>([]);
  const [operationFilter, setOperationFilter] = useState("");
  const [period, setPeriod] = useState("30");
  const fromDate = useMemo(() => period ? new Date(Date.now() - Number(period) * 24 * 60 * 60 * 1000).toISOString() : undefined, [period]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async (cursor?: string) => {
    try {
      const result = await api.activity(employeeId, { operation: operationFilter || undefined, from: fromDate, cursor, limit: 20 });
      setCurrent(result.user);
      setActivity((previous) => cursor ? [...previous, ...result.items] : result.items);
      setNextCursor(result.nextCursor);
    } catch (cause) { setError(errorText(cause)); }
  }, [api, employeeId, operationFilter, fromDate]);
  useEffect(() => { void load(); }, [load]);
  return <div className="page-stack admin-activity-page"><PageHeader back={{ label: "사용자·권한 관리로", href: withRouteContext("/employees", search), onClick: () => navigate(withRouteContext("/employees", search)) }} title={current ? `${current.name} 활동 로그` : "사용자 활동 로그"} description="이 사용자의 작업 기록을 확인합니다." />
    {error ? <div role="alert" className="banner--bad">{error}</div> : null}
    {current ? <><Card className="ucard"><div className="uwho"><span className="uav" aria-hidden="true">{current.name.slice(0, 1)}</span><div><h2 className="uname">{current.name}</h2><div className="umail">{current.email}</div></div></div><dl className="ustats"><div><dt>역할</dt><dd>{roleLabel[current.role]}</dd></div><div><dt>상태</dt><dd><StatusDot status={current.status} /></dd></div><div><dt>최근 로그인</dt><dd>{dotDateTime(current.lastLoginAt)}</dd></div></dl></Card>
    <Card className="inbox-card"><div className="inbox-toolbar"><select aria-label="작업 필터" value={operationFilter} onChange={(event) => setOperationFilter(event.target.value)}><option value="">작업: 전체</option><option value="LOGIN,LOGOUT">로그인·로그아웃</option><option value="REVIEW_REQUESTED">AI 심의 요청</option><option value="RA_RECHECK_REQUESTED">AI 추천 요청</option><option value="LEGAL_SENT">검토 요청</option><option value="REVIEW_CLOSED">심의 종료</option><option value="LEGAL_OPINION_SENT">검토 의견 전송</option></select><select aria-label="기간 필터" value={period} onChange={(event) => setPeriod(event.target.value)}><option value="30">기간: 최근 30일</option><option value="7">기간: 최근 7일</option><option value="">기간: 전체</option></select></div><DataTable rows={activity} getRowKey={(item) => item.activityId} emptyState="조건에 맞는 활동 기록이 없습니다." columns={[{ key: "date", header: "일시", render: (item) => <span className="inbox-date">{dotDateTime(item.occurredAt)}</span> }, { key: "operation", header: "작업", render: (item) => <strong>{operationLabel[item.operation] ?? item.operation}</strong> }, { key: "target", header: "대상", render: (item) => <span className="inbox-muted">{item.targetLabel ?? "–"}</span> }]} />{nextCursor ? <Button variant="secondary" disabled={loadingMore} onClick={() => { setLoadingMore(true); void load(nextCursor).finally(() => setLoadingMore(false)); }}>더 보기</Button> : null}</Card></> : !error ? <p role="status">불러오는 중</p> : null}
  </div>;
}
