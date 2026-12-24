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

/** 마이페이지 왼쪽 패널 (12/24 시안 A): 소속과 할 수 있는 일은 역할에 따라 화면에서 정한다 */
function teamLabel(account: Account): string {
  if (account.role === "admin") return "관리자";
  return account.department === "legal" ? "법무팀" : account.department === "marketing" ? "마케팅팀" : "–";
}
function canDoLabel(account: Account): string {
  if (account.role === "admin") return "사용자 관리, 활동 기록 확인";
  return account.department === "legal" ? "검토 의견 작성, 사내 규칙 승인" : "심의 요청, 재심의, 게시";
}

export function AccountPage({ provider }: { provider: DataProvider }) {
  const [state, setState] = useState<DataState<Account>>({ status: "loading" });
  const [form, setForm] = useState(initialForm);
  const [mutation, setMutation] = useState<DataState<PasswordUpdateResult> | null>(null);
  const { showToast } = useReviewToast();
  const load = useCallback(() => { setState({ status: "loading" }); void provider.getAccount().then(setState); }, [provider]);
  useEffect(() => { load(); }, [load]);
  // 고치기 시작하면 앞의 오류는 지운다
  const update = (key: keyof PasswordUpdateInput, value: string) => { setForm((current) => ({ ...current, [key]: value })); if (mutation?.status === "error") setMutation(null); };
  // 12/24: 오류는 해당 칸 바로 아래에 (검토하기의 식품 분류 오류처럼). 어느 칸인지 모르면 아래 띠로
  const failed = mutation?.status === "error" ? mutation.error : null;
  const errorField: keyof PasswordUpdateInput | null = !failed ? null
    : failed.code === "INVALID_CURRENT_PASSWORD" || failed.message.includes("현재 비밀번호") ? "currentPassword"
      : failed.code === "PASSWORD_POLICY_VIOLATION" || failed.message.includes("8자") ? "newPassword"
        : failed.message.includes("일치") ? "confirmation" : null;
  const errorOf = (key: keyof PasswordUpdateInput) => errorField === key ? failed?.message : undefined;
  // 12/24: 백엔드는 확인 칸을 받지 않으므로 보내기 전에 화면에서 두 칸이 같은지 본다. 다르면 보내지 않는다
  const save = (event: React.FormEvent<HTMLFormElement>) => { event.preventDefault(); if (form.newPassword !== form.confirmation) { setMutation({ status: "error", error: { kind: "unknown", message: "새 비밀번호가 일치하지 않습니다." } }); return; } setMutation({ status: "loading" }); void provider.updatePassword(form).then((result) => { setMutation(result); if (result.status === "ready") { setForm(initialForm); showToast("success", result.data.message); } }); };
  return <div className="page-stack account-page">
    <PageHeader title="마이페이지" description="내 계정 정보를 확인하고 비밀번호를 바꿉니다." />
    {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : <>
      {state.data.needsPasswordChange ? <div className="banner--info" role="status"><Icon name="info" size={18} />처음 발급받은 비밀번호예요. 새 비밀번호로 바꿔 주세요.</div> : null}
      {/* 12/24: 계정 정보와 비밀번호 변경을 한 상자로. 위에 이름·역할·이메일, 구분선 아래 비밀번호 변경 */}
      {/* 12/24 시안 A: 왼쪽 프로필 패널 + 오른쪽 비밀번호 변경. 좁은 화면에서는 위아래로 쌓인다 */}
      <Card className="account-form-card account-split">
        <div className="account-profile">
          <h2 className="account-profile__name">{state.data.name}</h2>
          <span className="account-profile__role">{roleLabel(state.data)}</span>
          <dl className="account-profile__facts">
            <div><span className="account-profile__icon" aria-hidden="true"><Icon name="mail" size={18} /></span><div><dt>아이디</dt><dd>{state.data.email}</dd></div></div>
            <div><span className="account-profile__icon" aria-hidden="true"><Icon name="users" size={18} /></span><div><dt>소속</dt><dd>{teamLabel(state.data)}</dd></div></div>
            <div><span className="account-profile__icon" aria-hidden="true"><Icon name="shield" size={18} /></span><div><dt>권한</dt><dd>{canDoLabel(state.data)}</dd></div></div>
          </dl>
        </div>
        <form className="account-form" onSubmit={save}>
          <h2 className="account-form__title"><Icon name="lock" size={18} />비밀번호 변경</h2>
          <TextField label="현재 비밀번호" type="password" autoComplete="current-password" value={form.currentPassword} error={errorOf("currentPassword")} onChange={(event) => update("currentPassword", event.target.value)} />
          <TextField label="새 비밀번호" hint="8자 이상, 영문과 숫자 포함" type="password" autoComplete="new-password" value={form.newPassword} error={errorOf("newPassword")} onChange={(event) => update("newPassword", event.target.value)} />
          <TextField label="새 비밀번호 확인" type="password" autoComplete="new-password" value={form.confirmation} error={errorOf("confirmation")} onChange={(event) => update("confirmation", event.target.value)} />
          {failed && !errorField ? <div className="banner--bad" role="alert">{failed.message}</div> : null}
          <div className="note"><Icon name="info" size={16} />첫 비밀번호는 관리자가 발급합니다. 바꾼 비밀번호는 바로 저장되고, 다음 로그인부터 적용됩니다.</div>
          <div className="actions"><Button type="submit" disabled={mutation?.status === "loading"}>저장</Button></div>
        </form>
      </Card>
    </>}
  </div>;
}
