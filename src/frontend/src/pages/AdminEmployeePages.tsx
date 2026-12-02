import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import type { AdminActivity, AdminRole, AdminStatus, AdminUser, AdminUsersApi } from "../api/adminUsersApi";
import { toApiError } from "../api/errors";
import { PageHeader } from "../components/layout/PageHeader";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable } from "../components/ui/DataTable";
import { withRouteContext } from "../utils/routeContext";

const roles: AdminRole[] = ["MARKETING", "LEGAL", "ADMIN"];
const statuses: AdminStatus[] = ["ACTIVE", "INACTIVE"];
const errorText = (error: unknown) => toApiError(error).message;

export function AdminEmployeesPage({ api }: { api: AdminUsersApi }) {
  const { search: routeSearch } = useLocation();
  const [query, setQuery] = useState("");
  const [applied, setApplied] = useState("");
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async (nextCursor?: string) => {
    setLoading(true); setError(null);
    try {
      const result = await api.list({ q: applied || undefined, cursor: nextCursor });
      setUsers((previous) => nextCursor ? [...previous, ...result.items] : result.items);
      setCursor(result.nextCursor);
    } catch (cause) { setError(errorText(cause)); }
    finally { setLoading(false); }
  }, [api, applied]);
  useEffect(() => { void load(); }, [load]);
  return <div className="page-stack">
    <PageHeader eyebrow="ADMIN" title="직원 관리" description="계정 역할과 상태를 관리합니다." actions={<Link className="button" to={withRouteContext("/employees/new", routeSearch)}>신규직원등록</Link>} />
    <Card><form onSubmit={(event) => { event.preventDefault(); setApplied(query.trim()); if (query.trim() === applied) void load(); }}><label className="field" htmlFor="admin-user-search">직원 검색 <input id="admin-user-search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="이름 또는 이메일" /></label> <Button type="submit">검색</Button></form></Card>
    {error ? <div role="alert" className="inline-error">{error}</div> : null}
    <Card><DataTable rows={users} getRowKey={(row) => row.userId} emptyState={loading ? "불러오는 중" : "등록된 직원이 없습니다."} columns={[
      { key: "name", header: "이름", render: (row) => <Link to={withRouteContext(`/employees/${encodeURIComponent(row.userId)}`, routeSearch)}>{row.name}</Link> },
      { key: "email", header: "이메일", render: (row) => row.email },
      { key: "role", header: "역할", render: (row) => row.role },
      { key: "status", header: "상태", render: (row) => row.status },
      { key: "lastLoginAt", header: "마지막 로그인", render: (row) => row.lastLoginAt ?? "-" },
    ]} />{cursor ? <Button variant="secondary" onClick={() => { void load(cursor); }}>더 보기</Button> : null}</Card>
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
  const [role, setRole] = useState<AdminRole>("MARKETING");
  const [status, setStatus] = useState<AdminStatus>("ACTIVE");
  const [toUserId, setToUserId] = useState("");
  const [handoverTargets, setHandoverTargets] = useState<AdminUser[]>([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      const result = await api.activity(employeeId);
      setCurrent(result.user); setRole(result.user.role); setStatus(result.user.status); setActivity(result.items);
    } catch (cause) { setError(errorText(cause)); }
  }, [api, employeeId]);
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
  return <div className="page-stack"><PageHeader eyebrow="ADMIN" title="직원 정보" description="역할, 상태와 업무 인계를 관리합니다." actions={<Link className="button button--secondary" to={withRouteContext("/employees", search)}>직원 목록</Link>} />
    {error ? <div role="alert" className="inline-error">{error}</div> : null}{message ? <div role="status" className="success-banner">{message}</div> : null}
    {current ? <Card><p>{current.name} · {current.email}</p><p>마지막 로그인: {current.lastLoginAt ?? "없음"}</p>
      <form onSubmit={(event) => { event.preventDefault(); void mutate(async () => { setCurrent(await api.update(employeeId, { role, status })); }, "변경되었습니다."); }} className="employee-form">
        <label className="field">역할 <select aria-label="역할" value={role} onChange={(event) => setRole(event.target.value as AdminRole)}>{roles.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
        <label className="field">상태 <select aria-label="상태" value={status} onChange={(event) => setStatus(event.target.value as AdminStatus)}>{statuses.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
        <Button type="submit" disabled={pending}>변경 저장</Button>
      </form>
      <hr /><h2>업무 인계</h2><label className="field">인계받을 마케팅 담당자 <select value={toUserId} onChange={(event) => setToUserId(event.target.value)}><option value="">선택 안 함</option>{handoverTargets.map((item) => <option key={item.userId} value={item.userId}>{item.name}</option>)}</select></label> <Button variant="secondary" disabled={pending} onClick={() => { void mutate(() => api.handover(employeeId, toUserId || undefined), "업무를 인계했습니다."); }}>인계 실행</Button>
      <hr /><Button variant="secondary" disabled={pending} onClick={() => { if (window.confirm("이 계정을 삭제하시겠습니까? 삭제 후 복구할 수 없습니다.")) void mutate(async () => { await api.delete(employeeId); navigate(withRouteContext("/employees", search)); }, "삭제되었습니다."); }}>계정 삭제</Button>
    </Card> : !error ? <p role="status">불러오는 중</p> : null}
    <Card><h2>활동 내역</h2>{activity.length ? <ul>{activity.map((item) => <li key={item.activityId}>{item.operation} · {item.occurredAt}{item.targetLabel ? ` · ${item.targetLabel}` : ""}</li>)}</ul> : <p>활동 내역이 없습니다.</p>}</Card>
  </div>;
}
