import { useCallback, useEffect, useState } from "react";
import type { DataProvider } from "../types/api";
import type { Account, DataState, PasswordUpdateInput, PasswordUpdateResult } from "../types/domain";
import { PageHeader } from "../components/layout/PageHeader";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { Icon } from "../components/ui/Icon";
import { StateView } from "../components/ui/StateView";
import { TextField } from "../components/ui/TextField";
import { useReviewToast } from "../components/ui/reviewToastContext";

const initialForm: PasswordUpdateInput = { currentPassword: "", newPassword: "", confirmation: "" };

// 시안 역할 표기: 마케팅 담당자 · 법무 담당자 · 관리자
function roleLabel(account: Account): string {
  if (account.role === "admin") return "관리자";
  if (account.department === "marketing") return "마케팅 담당자";
  if (account.department === "legal") return "법무 담당자";
  return "담당자";
}

export function AccountPage({ provider }: { provider: DataProvider }) {
  const [state, setState] = useState<DataState<Account>>({ status: "loading" });
  const [form, setForm] = useState(initialForm);
  const [mutation, setMutation] = useState<DataState<PasswordUpdateResult> | null>(null);
  const { showToast } = useReviewToast();
  const load = useCallback(() => { setState({ status: "loading" }); void provider.getAccount().then(setState); }, [provider]);
  useEffect(() => { load(); }, [load]);
  const update = (key: keyof PasswordUpdateInput, value: string) => setForm((current) => ({ ...current, [key]: value }));
  const save = (event: React.FormEvent<HTMLFormElement>) => { event.preventDefault(); setMutation({ status: "loading" }); void provider.updatePassword(form).then((result) => { setMutation(result); if (result.status === "ready") { setForm(initialForm); showToast("success", result.data.message); } }); };
  return <div className="page-stack account-page">
    <PageHeader title="마이페이지" description="내 계정 정보를 확인하고 비밀번호를 바꿉니다." />
    {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : <>
      <Card className="ucard">
        <div className="uwho"><span className="uav" aria-hidden="true">{state.data.name.trim().charAt(0)}</span><div><h2 className="uname">{state.data.name}</h2><div className="umail">{state.data.email}</div></div></div>
        <dl className="ustats"><div><dt>역할</dt><dd>{roleLabel(state.data)}</dd></div><div><dt>아이디</dt><dd>{state.data.email}</dd></div></dl>
      </Card>
      {state.data.needsPasswordChange ? <div className="banner--info" role="status"><Icon name="info" size={18} />처음 발급받은 비밀번호예요. 새 비밀번호로 바꿔 주세요.</div> : null}
      <Card className="account-form-card">
        <form className="account-form" onSubmit={save}>
          <h2>비밀번호 변경</h2>
          <TextField label="현재 비밀번호" type="password" autoComplete="current-password" value={form.currentPassword} onChange={(event) => update("currentPassword", event.target.value)} />
          <TextField label="새 비밀번호" hint="8자 이상, 영문·숫자 포함" type="password" autoComplete="new-password" value={form.newPassword} onChange={(event) => update("newPassword", event.target.value)} />
          <TextField label="새 비밀번호 확인" type="password" autoComplete="new-password" value={form.confirmation} onChange={(event) => update("confirmation", event.target.value)} />
          {mutation?.status === "error" ? <div className="banner--bad" role="alert">{mutation.error.message}</div> : null}
          <div className="note"><Icon name="info" size={16} />첫 비밀번호는 관리자가 발급합니다. 바꾼 비밀번호는 바로 저장되고, 다음 로그인부터 적용됩니다.</div>
          <div className="actions"><Button type="submit" disabled={mutation?.status === "loading"}>저장</Button></div>
        </form>
      </Card>
    </>}
  </div>;
}
