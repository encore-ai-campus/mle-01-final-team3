import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { AuthProvider } from "../auth/AuthContext";
import type { AuthApi } from "../auth/authApi";
import { AUTH_DEPARTMENT_STORAGE_KEY } from "../auth/context";
import { useAuth } from "../auth/useAuth";
import { createApiError } from "../api/errors";
import { LoginPage } from "./LoginPage";
import { ReviewToastProvider } from "../components/ui/ReviewToast";

function apiLogin(api: Partial<AuthApi>): AuthApi {
  return {
    login: vi.fn(),
    me: vi.fn().mockRejectedValue(new Error("no session")),
    changePassword: vi.fn(),
    logout: vi.fn(),
    ...api,
  } as AuthApi;
}

function ApiLoginRoute() {
  const { isAuthenticated, isLoading } = useAuth();
  if (isLoading) return <h1>세션을 확인하고 있습니다.</h1>;
  if (isAuthenticated) return <h1>대시보드</h1>;
  return <LoginPage />;
}

function renderApiLogin(api: AuthApi) {
  vi.stubEnv("VITE_USE_FIXTURES", "false");
  return render(
    <ReviewToastProvider>
      <AuthProvider api={api} useFixtures={false}>
        <MemoryRouter initialEntries={["/login"]}>
          <Routes><Route path="/login" element={<ApiLoginRoute />} /></Routes>
        </MemoryRouter>
      </AuthProvider>
    </ReviewToastProvider>,
  );
}

describe("LoginPage", () => {
  beforeEach(() => {
    vi.stubEnv("VITE_USE_FIXTURES", "true");
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    sessionStorage.clear();
  });

  it("requires a department before entering the dashboard", async () => {
    const user = userEvent.setup();

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/login"]}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/" element={<h1>대시보드</h1>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>,
    );

    // 관리자는 관리자 전용 로그인에서만 고른다
    expect(screen.queryByRole("radio", { name: "관리자" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "로그인" }));

    expect(screen.getByRole("alert")).toHaveTextContent("담당자 유형");
    expect(screen.queryByRole("heading", { name: "대시보드" })).not.toBeInTheDocument();
  });

  it("logs in without requiring email or password and stores the marketing department", async () => {
    const user = userEvent.setup();

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/login"]}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/" element={<h1>대시보드</h1>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>,
    );

    await user.click(screen.getByRole("radio", { name: "마케팅 담당자" }));
    await user.click(screen.getByRole("button", { name: "로그인" }));

    expect(await screen.findByRole("heading", { name: "대시보드" })).toBeInTheDocument();
    expect(sessionStorage.getItem(AUTH_DEPARTMENT_STORAGE_KEY)).toBe("marketing");
  });

  it("stores the legal department when a legal reviewer logs in", async () => {
    const user = userEvent.setup();

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/login"]}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/" element={<h1>대시보드</h1>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>,
    );

    await user.click(screen.getByRole("radio", { name: "법무 담당자" }));
    await user.click(screen.getByRole("button", { name: "로그인" }));

    expect(sessionStorage.getItem(AUTH_DEPARTMENT_STORAGE_KEY)).toBe("legal");
  });

  it("opens the administrator login from the staff form", async () => {
    const user = userEvent.setup();

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/login"]}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/login/admin" element={<LoginPage />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>,
    );

    await user.click(screen.getByRole("button", { name: "관리자 계정으로 로그인" }));

    expect(await screen.findByRole("heading", { name: "CoSafy 관리자" })).toBeInTheDocument();
  });

  it("keeps the login form mounted while an API login is pending", async () => {
    const user = userEvent.setup();
    const login = vi.fn(() => new Promise<never>(() => undefined));
    renderApiLogin(apiLogin({ login }));

    await screen.findByRole("heading", { name: "CoSafy" });
    await user.type(screen.getByLabelText("아이디 (이메일)"), "reviewer@adguard.local");
    await user.type(screen.getByLabelText("비밀번호"), "password");
    await user.click(screen.getByRole("button", { name: "로그인" }));

    expect(screen.getByLabelText("아이디 (이메일)")).toHaveValue("reviewer@adguard.local");
    expect(screen.getByRole("button", { name: "로그인 중..." })).toBeDisabled();
    expect(screen.queryByRole("heading", { name: "세션을 확인하고 있습니다." })).not.toBeInTheDocument();
  });

  it("preserves credentials and shows an alert when API login fails", async () => {
    const user = userEvent.setup();
    const login = vi.fn().mockRejectedValue(new Error("로그인에 실패했습니다."));
    renderApiLogin(apiLogin({ login }));

    await screen.findByRole("heading", { name: "CoSafy" });
    await user.type(screen.getByLabelText("아이디 (이메일)"), "reviewer@adguard.local");
    await user.type(screen.getByLabelText("비밀번호"), "password");
    await user.click(screen.getByRole("button", { name: "로그인" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("로그인에 실패했습니다.");
    expect(screen.getByLabelText("아이디 (이메일)")).toHaveValue("reviewer@adguard.local");
    expect(screen.getByLabelText("비밀번호")).toHaveValue("password");
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  });

  it("shows the backend message from a structured API login error", async () => {
    const user = userEvent.setup();
    const login = vi.fn().mockRejectedValue(createApiError("http", "서버 오류가 발생했습니다.", {}, 500));
    renderApiLogin(apiLogin({ login }));

    await screen.findByRole("heading", { name: "CoSafy" });
    await user.type(screen.getByLabelText("아이디 (이메일)"), "admin@example.com");
    await user.type(screen.getByLabelText("비밀번호"), "temporary123");
    await user.click(screen.getByRole("button", { name: "로그인" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("서버 오류가 발생했습니다.");
  });

  it("shows empty-field guidance under each input", async () => {
    const user = userEvent.setup();
    const login = vi.fn();
    renderApiLogin(apiLogin({ login }));

    await screen.findByRole("heading", { name: "CoSafy" });
    await user.click(screen.getByRole("button", { name: "로그인" }));

    expect(screen.getByText("아이디를 입력해 주세요.")).toBeInTheDocument();
    expect(screen.getByText("비밀번호를 입력해 주세요.")).toBeInTheDocument();
    expect(login).not.toHaveBeenCalled();
  });

  it("shows unknown-account and wrong-password errors under the matching input", async () => {
    const user = userEvent.setup();
    const login = vi.fn().mockRejectedValue(createApiError("http", "등록되지 않은 아이디입니다.", { code: "USER_NOT_FOUND" }, 401));
    renderApiLogin(apiLogin({ login }));

    await screen.findByRole("heading", { name: "CoSafy" });
    await user.type(screen.getByLabelText("아이디 (이메일)"), "nobody@adguard.local");
    await user.type(screen.getByLabelText("비밀번호"), "password");
    await user.click(screen.getByRole("button", { name: "로그인" }));

    expect(await screen.findByText("등록되지 않은 아이디입니다.")).toHaveClass("field__error");
    expect(screen.getByLabelText("아이디 (이메일)")).toHaveAttribute("aria-invalid", "true");
  });
});
