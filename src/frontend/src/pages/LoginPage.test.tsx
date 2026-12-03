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
  return render(
    <AuthProvider api={api} useFixtures={false}>
      <MemoryRouter initialEntries={["/login"]}>
        <Routes><Route path="/login" element={<ApiLoginRoute />} /></Routes>
      </MemoryRouter>
    </AuthProvider>,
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

  it("returns to the previous page when the user clicks exit", async () => {
    const user = userEvent.setup();

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/previous", "/login"]} initialIndex={1}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/previous" element={<h1>이전 페이지</h1>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>,
    );

    await user.click(screen.getByRole("button", { name: "나가기" }));

    expect(await screen.findByRole("heading", { name: "이전 페이지" })).toBeInTheDocument();
  });

  it("keeps the login form mounted while an API login is pending", async () => {
    const user = userEvent.setup();
    const login = vi.fn(() => new Promise<never>(() => undefined));
    renderApiLogin(apiLogin({ login }));

    await screen.findByRole("heading", { name: "로그인" });
    await user.type(screen.getByLabelText("이메일 주소"), "reviewer@adguard.local");
    await user.type(screen.getByLabelText("비밀번호"), "password");
    await user.click(screen.getByRole("radio", { name: "마케팅 담당자" }));
    await user.click(screen.getByRole("button", { name: "로그인" }));

    expect(screen.getByLabelText("이메일 주소")).toHaveValue("reviewer@adguard.local");
    expect(screen.getByRole("button", { name: "로그인 중..." })).toBeDisabled();
    expect(screen.queryByRole("heading", { name: "세션을 확인하고 있습니다." })).not.toBeInTheDocument();
  });

  it("preserves credentials and shows an alert when API login fails", async () => {
    const user = userEvent.setup();
    const login = vi.fn().mockRejectedValue(new Error("로그인에 실패했습니다."));
    renderApiLogin(apiLogin({ login }));

    await screen.findByRole("heading", { name: "로그인" });
    await user.type(screen.getByLabelText("이메일 주소"), "reviewer@adguard.local");
    await user.type(screen.getByLabelText("비밀번호"), "password");
    await user.click(screen.getByRole("radio", { name: "법무 담당자" }));
    await user.click(screen.getByRole("button", { name: "로그인" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("로그인에 실패했습니다.");
    expect(screen.getByLabelText("이메일 주소")).toHaveValue("reviewer@adguard.local");
    expect(screen.getByLabelText("비밀번호")).toHaveValue("password");
    expect(screen.getByRole("radio", { name: "법무 담당자" })).toBeChecked();
  });

  it("shows the backend message from a structured API login error", async () => {
    const user = userEvent.setup();
    const login = vi.fn().mockRejectedValue(createApiError("http", "서버 오류가 발생했습니다.", {}, 500));
    renderApiLogin(apiLogin({ login }));

    await screen.findByRole("heading", { name: "로그인" });
    await user.type(screen.getByLabelText("이메일 주소"), "admin@example.com");
    await user.type(screen.getByLabelText("비밀번호"), "temporary123");
    await user.click(screen.getByRole("radio", { name: "관리자" }));
    await user.click(screen.getByRole("button", { name: "로그인" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("서버 오류가 발생했습니다.");
  });
});
