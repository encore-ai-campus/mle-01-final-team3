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

const roles: AdminRole[] = ["MARKETING", "LEGAL", "ADMIN"];
const statuses: AdminStatus[] = ["ACTIVE", "INACTIVE"];
const roleLabel: Record<AdminRole, string> = { MARKETING: "마케팅 담당자", LEGAL: "법무 담당자", ADMIN: "관리자" };
const statusLabel: Record<AdminStatus, string> = { ACTIVE: "활성", INACTIVE: "비활성" };
const operationLabel: Record<string, string> = { LOGIN: "로그인", LOGOUT: "로그아웃", REVIEW_REQUESTED: "AI 심의 요청", RA_RECHECK_REQUESTED: "AI 추천 요청", SUGGESTION_RECHECKED: "재심의 요청", SUGGESTION_DISMISSED: "추천 문구 거절", RUN_RETRIED: "심의 재시도", LEGAL_SENT: "검토 요청", REPORT_VIEWED: "보고서 확인", LEGAL_OPINION_SENT: "검토 의견 전송", REVIEW_CLOSED: "심의 종료", USER_CREATED: "사용자 등록", USER_UPDATED: "사용자 수정", WORK_HANDED_OVER: "업무 인계", USER_DELETED: "사용자 삭제" };
const errorText = (error: unknown) => toApiError(error).message;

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
  const [notice, setNotice] = useState<string | null>(null);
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
      setCreateOpen(false); setName(""); setEmail(""); setTemporaryPassword(""); setNotice("사용자를 등록했습니다.");
      await load();
    } catch (cause) { setError(errorText(cause)); }
    finally { setSaving(false); }
  };
  const saveEdit = async (event: FormEvent) => {
    event.preventDefault(); if (!editUser) return;
    setSaving(true); setError(null);
    try {
      await api.update(editUser.userId, { role, status });
      setEditUser(null); setNotice("사용자 정보를 수정했습니다."); await load();
    } catch (cause) { setError(errorText(cause)); }
    finally { setSaving(false); }
  };
  const deleteEdit = async () => {
    if (!editUser || !window.confirm(`${editUser.name} (${editUser.email}) 계정을 영구 삭제하시겠습니까? 삭제 후 복구할 수 없습니다.`)) return;
    setSaving(true); setError(null);
    try {
      await api.delete(editUser.userId);
      setEditUser(null); setNotice("사용자를 삭제했습니다."); await load();
    } catch (cause) { setError(errorText(cause)); }
    finally { setSaving(false); }
  };
  return <div className="page-stack">
    <PageHeader title="사용자·권한 관리" description="사용자를 등록하고 역할별 권한을 관리합니다." actions={<Button onClick={() => { setError(null); setCreateOpen(true); }}>+ 사용자 등록</Button>} />
    <Card><form className="admin-user-filters" onSubmit={(event) => { event.preventDefault(); setApplied(query.trim()); if (query.trim() === applied) void load(); }}><label className="field" htmlFor="admin-user-search">이름·이메일 검색 <input id="admin-user-search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="이름·이메일 검색" /></label><label className="field">역할 <select aria-label="역할 필터" value={roleFilter} onChange={(event) => setRoleFilter(event.target.value as AdminRole | "")}><option value="">역할: 전체</option>{roles.map((item) => <option key={item} value={item}>{roleLabel[item]}</option>)}</select></label><label className="field">상태 <select aria-label="상태 필터" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as AdminStatus | "")}><option value="">상태: 전체</option>{statuses.map((item) => <option key={item} value={item}>{statusLabel[item]}</option>)}</select></label><Button type="submit">검색</Button></form></Card>
    {notice ? <div role="status" className="success-banner">{notice}</div> : null}
    {error ? <div role="alert" className="inline-error">{error}</div> : null}
    <Card><DataTable rows={users} getRowKey={(row) => row.userId} emptyState={loading ? "불러오는 중" : "등록된 직원이 없습니다."} columns={[
      { key: "name", header: "이름", render: (row) => <Link to={withRouteContext(`/employees/${encodeURIComponent(row.userId)}`, routeSearch)}>{row.name}</Link> },
      { key: "email", header: "이메일", render: (row) => row.email },
      { key: "role", header: "역할", render: (row) => roleLabel[row.role] },
      { key: "status", header: "상태", render: (row) => statusLabel[row.status] },
      { key: "lastLoginAt", header: "최근 로그인", render: (row) => row.lastLoginAt?.slice(0, 16).replace("T", " ") ?? "—" },
      { key: "edit", header: "", render: (row) => <Button variant="secondary" onClick={() => { setEditUser(row); setRole(row.role); setStatus(row.status); setError(null); }}>수정</Button> },
    ]} />{cursor ? <Button variant="secondary" onClick={() => { void load(cursor); }}>더 보기</Button> : null}</Card>
    <Dialog open={createOpen} title="사용자 등록" description="등록한 사용자는 역할에 맞는 화면으로 로그인됩니다." onClose={() => { if (!saving) setCreateOpen(false); }}><form className="employee-form" onSubmit={(event) => { void saveCreate(event); }}><label className="field">이름<input aria-label="이름" required value={name} onChange={(event) => setName(event.target.value)} /></label><label className="field">이메일 (아이디)<input aria-label="이메일 (아이디)" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label><label className="field">임시 비밀번호<input aria-label="임시 비밀번호" type="password" required minLength={8} value={temporaryPassword} onChange={(event) => setTemporaryPassword(event.target.value)} /></label><p className="field__hint">임시 비밀번호를 담당자에게 전달하고 첫 로그인 후 변경을 안내해 주세요.</p><fieldset className="admin-role-options"><legend>역할</legend>{roles.map((item) => <label key={item}><input type="radio" name="new-role" checked={role === item} onChange={() => setRole(item)} />{roleLabel[item]}</label>)}</fieldset>{error ? <p role="alert" className="field__error">{error}</p> : null}<div className="dialog-actions"><Button variant="secondary" type="button" onClick={() => setCreateOpen(false)}>취소</Button><Button type="submit" disabled={saving}>{saving ? "등록 중…" : "등록"}</Button></div></form></Dialog>
    <Dialog open={editUser !== null} title="사용자 정보 수정" description={editUser ? `${editUser.name} · ${editUser.email}` : undefined} onClose={() => { if (!saving) setEditUser(null); }}><form className="employee-form" onSubmit={(event) => { void saveEdit(event); }}><label className="field">역할<select aria-label="수정 역할" value={role} onChange={(event) => setRole(event.target.value as AdminRole)}>{roles.map((item) => <option key={item} value={item}>{roleLabel[item]}</option>)}</select></label><label className="field">상태<select aria-label="수정 상태" value={status} onChange={(event) => setStatus(event.target.value as AdminStatus)}>{statuses.map((item) => <option key={item} value={item}>{statusLabel[item]}</option>)}</select></label><p className="field__hint">비활성화하면 로그인만 제한되고 계정은 유지됩니다.</p>{error ? <p role="alert" className="field__error">{error}</p> : null}<div className="dialog-actions"><Button variant="secondary" type="button" disabled={saving} onClick={() => setEditUser(null)}>취소</Button><Button type="submit" disabled={saving}>{saving ? "저장 중…" : "저장"}</Button></div></form><div className="admin-account-delete"><h3>계정 삭제</h3><p>삭제 후 복구할 수 없습니다. 비활성화와는 별개로 처리됩니다.</p><Button variant="danger" disabled={saving} onClick={() => { void deleteEdit(); }}>{saving ? "처리 중…" : "계정 삭제"}</Button></div></Dialog>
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
  return <div className="page-stack"><PageHeader eyebrow="ADMIN" title="신규직원등록" description="관리자 API에 계정을 등록합니다." actions={<Link className="button button--secondary" to={withRouteContext("/employees", search)}>직원 목록</Link>} />
    <Card><form onSubmit={(event) => { void submit(event); }} className="employee-form">
      <label className="field">이름 <input aria-label="이름" required value={name} onChange={(event) => setName(event.target.value)} /></label>
      <label className="field">이메일 <input aria-label="이메일" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
      <label className="field">역할 <select aria-label="역할" value={role} onChange={(event) => setRole(event.target.value as AdminRole)}>{roles.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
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
  const [role, setRole] = useState<AdminRole>("MARKETING");
  const [status, setStatus] = useState<AdminStatus>("ACTIVE");
  const [toUserId, setToUserId] = useState("");
  const [handoverTargets, setHandoverTargets] = useState<AdminUser[]>([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const load = useCallback(async (cursor?: string) => {
    try {
      const result = await api.activity(employeeId, { operation: operationFilter || undefined, from: fromDate, cursor, limit: 20 });
      setCurrent(result.user); setRole(result.user.role); setStatus(result.user.status);
      setActivity((previous) => cursor ? [...previous, ...result.items] : result.items);
      setNextCursor(result.nextCursor);
    } catch (cause) { setError(errorText(cause)); }
  }, [api, employeeId, operationFilter, fromDate]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    let active = true;
    void api.list({ role: "MARKETING", status: "ACTIVE", limit: 100 }).then((result) => {
      if (active) setHandoverTargets(result.items.filter((item) => item.userId !== employeeId));
    }).catch(() => undefined);
    return () => { active = false; };
  }, [api, employeeId]);
  const mutate = async (work: () => Promise<unknown>, success: string) => {
    setPending(true); setError(null); setMessage(null);
    try { await work(); setMessage(success); await load(); }
    catch (cause) { setError(errorText(cause)); }
    finally { setPending(false); }
  };
  return <div className="page-stack admin-activity-page"><Link className="text-link" to={withRouteContext("/employees", search)}>〈 사용자·권한 관리로</Link><PageHeader title={current ? `${current.name} 활동 로그` : "사용자 활동 로그"} description="이 사용자의 작업 기록을 확인합니다." />
    {error ? <div role="alert" className="inline-error">{error}</div> : null}{message ? <div role="status" className="success-banner">{message}</div> : null}
    {current ? <><Card className="admin-activity-profile"><div className="avatar" aria-hidden="true">{current.name.slice(0, 1)}</div><div><h2>{current.name}</h2><p>{current.email}</p></div><dl><div><dt>역할</dt><dd>{roleLabel[current.role]}</dd></div><div><dt>상태</dt><dd>{statusLabel[current.status]}</dd></div><div><dt>최근 로그인</dt><dd>{current.lastLoginAt?.slice(0, 16).replace("T", " ") ?? "—"}</dd></div></dl></Card>
    <Card><div className="admin-activity-filters"><label className="field">작업<select aria-label="작업 필터" value={operationFilter} onChange={(event) => setOperationFilter(event.target.value)}><option value="">작업: 전체</option><option value="LOGIN,LOGOUT">로그인·로그아웃</option><option value="REVIEW_REQUESTED">AI 심의 요청</option><option value="RA_RECHECK_REQUESTED">AI 추천 요청</option><option value="LEGAL_SENT">검토 요청</option><option value="REVIEW_CLOSED">심의 종료</option><option value="LEGAL_OPINION_SENT">검토 의견 전송</option></select></label><label className="field">기간<select aria-label="기간 필터" value={period} onChange={(event) => setPeriod(event.target.value)}><option value="30">기간: 최근 30일</option><option value="7">최근 7일</option><option value="">전체 기간</option></select></label></div><DataTable rows={activity} getRowKey={(item) => item.activityId} emptyState="조건에 맞는 활동 기록이 없습니다." columns={[{ key: "date", header: "일시", render: (item) => item.occurredAt.slice(0, 16).replace("T", " ") }, { key: "operation", header: "작업", render: (item) => operationLabel[item.operation] ?? item.operation }, { key: "target", header: "대상", render: (item) => item.targetLabel ?? "—" }]} />{nextCursor ? <Button variant="secondary" disabled={loadingMore} onClick={() => { setLoadingMore(true); void load(nextCursor).finally(() => setLoadingMore(false)); }}>더 보기</Button> : null}</Card>
    <details className="admin-activity-management"><summary>직원 정보 수정</summary><Card>
      <h2>역할과 계정 상태</h2><p>비활성화하면 로그인이 제한되며 계정과 활동 기록은 유지됩니다.</p>
      <form onSubmit={(event) => { event.preventDefault(); void mutate(async () => { setCurrent(await api.update(employeeId, { role, status })); }, "변경되었습니다."); }} className="employee-form">
        <label className="field">역할 <select aria-label="역할" value={role} onChange={(event) => setRole(event.target.value as AdminRole)}>{roles.map((item) => <option key={item} value={item}>{roleLabel[item]}</option>)}</select></label>
        <label className="field">상태 <select aria-label="상태" value={status} onChange={(event) => setStatus(event.target.value as AdminStatus)}>{statuses.map((item) => <option key={item} value={item}>{statusLabel[item]}</option>)}</select></label>
        <Button type="submit" disabled={pending}>변경 저장</Button>
      </form>
      <hr /><h2>업무 인계</h2><label className="field">인계받을 마케팅 담당자 <select value={toUserId} onChange={(event) => setToUserId(event.target.value)}><option value="">선택 안 함</option>{handoverTargets.map((item) => <option key={item.userId} value={item.userId}>{item.name}</option>)}</select></label> <Button variant="secondary" disabled={pending} onClick={() => { void mutate(() => api.handover(employeeId, toUserId || undefined), "업무를 인계했습니다."); }}>인계 실행</Button>
    </Card></details>
    <Card className="admin-account-delete"><h2>계정 삭제</h2><p>계정을 영구 삭제합니다. 비활성화와 다르며 삭제 후 복구할 수 없습니다.</p><Button variant="danger" disabled={pending} onClick={() => { if (window.confirm(`${current.name} (${current.email}) 계정을 영구 삭제하시겠습니까? 삭제 후 복구할 수 없습니다.`)) void mutate(async () => { await api.delete(employeeId); navigate(withRouteContext("/employees", search)); }, "삭제되었습니다."); }}>계정 삭제</Button></Card></> : !error ? <p role="status">불러오는 중</p> : null}
  </div>;
}
