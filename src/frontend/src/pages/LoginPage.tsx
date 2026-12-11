import { useState, type FormEvent } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/useAuth";
import type { AuthDepartment } from "../auth/context";
import { Button } from "../components/ui/Button";
import { TextField } from "../components/ui/TextField";
import { withRouteContext } from "../utils/routeContext";
import { Icon } from "../components/ui/Icon";
import { useReviewToast } from "../components/ui/reviewToastContext";

interface LoginLocationState {
  from?: string;
}

type LoginRole = AuthDepartment | "admin";

const roleOptions: Array<{ value: LoginRole; label: string }> = [
  { value: "marketing", label: "마케팅 담당자" },
  { value: "legal", label: "법무 담당자" },
  { value: "admin", label: "관리자" },
];

export function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { login, isLoggingIn } = useAuth();
  const useFixtures = import.meta.env.VITE_USE_FIXTURES !== "false" || new URLSearchParams(location.search).get("demo") === "true";
  const isAdminLogin = location.pathname === "/login/admin";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<LoginRole | "">("");
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<{ email?: string; password?: string }>({});
  const { showToast } = useReviewToast();
  const state = location.state as LoginLocationState | null;

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (useFixtures && !role && !isAdminLogin) {
      setError("담당자 유형 또는 관리자 유형을 선택해 주세요.");
      return;
    }

    setError(null);
    // 시안 L-2·L-8: 빈칸은 칸 아래에 입력 안내
    if (!useFixtures) {
      const empty = { email: email.trim() ? undefined : "아이디를 입력해 주세요.", password: password ? undefined : "비밀번호를 입력해 주세요." };
      setFieldErrors(empty);
      if (empty.email || empty.password) return;
    }
    try {
      await login({
        email,
        password,
        loginType: isAdminLogin || role === "admin" ? "ADMIN" : "STAFF",
        department: isAdminLogin || role === "admin" ? undefined : role || undefined,
      });
      navigate(withRouteContext(state?.from ?? "/", location.search), { replace: true });
    } catch (loginError) {
      const message = typeof loginError === "object" && loginError !== null && "message" in loginError
        && typeof loginError.message === "string" ? loginError.message : "로그인에 실패했습니다.";
      const code = typeof loginError === "object" && loginError !== null && "code" in loginError ? loginError.code : undefined;
      // 시안 L-3·L-4: 아이디·비밀번호 오류는 칸 아래, 그 밖(비활성·관리자 권한 없음 등)은 오른쪽 아래 알림
      if (code === "USER_NOT_FOUND") setFieldErrors({ email: message });
      else if (code === "INVALID_PASSWORD") setFieldErrors({ password: message });
      else if (useFixtures) setError(message);
      else showToast("error", message);
    }
  };

  return (
    <main className="login-page">
      <section className="login-card" aria-labelledby="login-title">
        <div className="login-card__brand" aria-hidden="true"><Icon name="check" size={22} /></div>
        {isAdminLogin ? <p className="login-card__admin-label">관리자 전용</p> : null}
        <h1 id="login-title">CoSafy{isAdminLogin ? " 관리자" : ""}</h1>
        {!isAdminLogin ? <p className="login-card__description">광고 문구 AI 심의 및 법무 검토 시스템</p> : null}
        <form className="login-form" noValidate onSubmit={submit} aria-busy={isLoggingIn}>
          <TextField label="아이디 (이메일)" type="email" autoComplete="username" placeholder={isAdminLogin ? "admin@company.com" : "name@company.com"} value={email} onChange={(event) => setEmail(event.target.value)} error={fieldErrors.email} />
          <TextField label="비밀번호" type="password" autoComplete="current-password" placeholder="비밀번호" value={password} onChange={(event) => setPassword(event.target.value)} error={fieldErrors.password} />
          {useFixtures && !isAdminLogin ? <fieldset className="login-role-fieldset" aria-describedby={error ? "login-error" : undefined}>
            <legend>로그인 사용자 유형</legend>
            <div className="login-role-options">
              {roleOptions.map((option) => (
                <label className="login-role-option" key={option.value}>
                  <input type="radio" name="role" value={option.value} checked={role === option.value} onChange={() => setRole(option.value)} />
                  <span>{option.label}</span>
                </label>
              ))}
            </div>
            {error ? <p id="login-error" className="field__error" role="alert">{error}</p> : null}
          </fieldset> : null}
          {error && (useFixtures && isAdminLogin) ? <p id="login-error" className="field__error" role="alert">{error}</p> : null}
          <div className="login-form__actions">
            <Button type="submit" disabled={isLoggingIn}>{isLoggingIn ? "로그인 중..." : "로그인"}</Button>
          </div>
        </form>
        <button type="button" className="login-card__switch" onClick={() => { setError(null); setFieldErrors({}); navigate(withRouteContext(isAdminLogin ? "/login" : "/login/admin", location.search)); }}>{isAdminLogin ? "← 담당자 로그인으로 돌아가기" : "관리자 계정으로 로그인"}</button>
        {useFixtures ? <p className="login-card__notice">베타 버전에서는 이메일과 비밀번호를 입력하지 않아도 로그인할 수 있습니다.</p> : null}
      </section>
    </main>
  );
}
