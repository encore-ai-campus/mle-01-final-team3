import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";

describe("App routes", () => {
  beforeEach(() => {
    vi.stubEnv("VITE_USE_FIXTURES", "true");
    sessionStorage.setItem("food-ad-review:authenticated", "true");
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    sessionStorage.clear();
  });

  it("redirects unauthenticated visitors to the login page", async () => {
    sessionStorage.clear();
    window.history.pushState({}, "", "/reviews");
    render(<App />);

    expect(await screen.findByRole("heading", { name: "AdGuard AI" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "로그인" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "관리자 계정으로 로그인" })).toBeInTheDocument();
  });

  it("renders the ad check route", () => {
    window.history.pushState({}, "", "/checks/new");
    render(<App />);
    expect(screen.getByRole("heading", { name: "광고 문구 검토하기" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "심의 요청" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "임시 저장" })).not.toBeInTheDocument();
  });

  it("removes the fixed workflow screen", async () => {
    window.history.pushState({}, "", "/workflow");
    render(<App />);
    expect(await screen.findByRole("heading", { name: "페이지를 찾을 수 없습니다" })).toBeInTheDocument();
  });

  it.each([
    ["ADMIN", "/", "사용자·권한 관리", ["대시보드", "검토함", "광고 문구 검사", "법무 검토 제출"]],
    ["MARKETING", "/legal-submissions", "이 화면을 사용할 권한이 없습니다", ["법무 검토 제출", "직원 관리"]],
    ["LEGAL", "/reviews", "이 화면을 사용할 권한이 없습니다", ["광고 문구 검사", "직원 관리"]],
  ] as const)("matches API navigation and routes for %s", async (role, path, heading, hiddenLinks) => {
    vi.stubEnv("VITE_USE_FIXTURES", "false");
    vi.stubEnv("VITE_API_BASE_URL", "http://backend.test/api/v1");
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      const endpoint = new URL(url).pathname;
      const body = endpoint === "/api/v1/me"
        ? { userId: "usr_1", name: role, email: `${role.toLowerCase()}@example.com`, role, mustChangePassword: false }
        : endpoint === "/api/v1/admin/users"
          ? { items: [], nextCursor: null }
          : { unreadCount: 0, menuBadges: { inbox: false, sentList: false } };
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }));
    window.history.pushState({}, "", path);
    render(<App />);

    expect(await screen.findByRole("heading", { name: heading })).toBeInTheDocument();
    for (const label of hiddenLinks) expect(screen.queryByRole("link", { name: label })).not.toBeInTheDocument();
    if (role === "LEGAL") expect(screen.getByRole("link", { name: "검토함" })).toHaveAttribute("href", "/legal-submissions");
    expect(screen.queryByRole("link", { name: "검토 요청 내역" })).not.toBeInTheDocument();
  });

  it("renders the unknown route state", () => {
    window.history.pushState({}, "", "/unknown");
    render(<App />);
    expect(screen.getByRole("heading", { name: "페이지를 찾을 수 없습니다" })).toBeInTheDocument();
  });

  it("exposes admin pages without a role query in the default access mode", async () => {
    window.history.pushState({}, "", "/employees?demo=true");
    render(<App />);

    expect(await screen.findByRole("heading", { name: "직원 관리" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "직원 등록" })).toBeInTheDocument();
  });

  it("keeps admin pages available with the explicit admin context", async () => {
    window.history.pushState({}, "", "/employees?demo=true&role=admin");
    render(<App />);

    expect(await screen.findByRole("heading", { name: "직원 관리" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "신규직원등록" })).toHaveAttribute("href", "/employees/new?demo=true&role=admin");
  });

  it("requires a server session before reaching employee routes in API mode", async () => {
    vi.stubEnv("VITE_USE_FIXTURES", "false");
    window.history.pushState({}, "", "/employees");
    render(<App />);

    expect(await screen.findByRole("heading", { name: "AdGuard AI" })).toBeInTheDocument();
  });

  it("shows legal outcome actions regardless of the team query in the default access mode", async () => {
    window.history.pushState({}, "", "/reviews/fixture-review-3?team=marketing");
    render(<App />);

    expect(await screen.findByRole("heading", { name: "[법무]광고 문구 검토 보고서" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "진행 가능" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "보완 필요" })).toBeInTheDocument();
  });

  it("restores the admin and legal restrictions when role gating is enabled", async () => {
    vi.stubEnv("VITE_ROLE_GATING", "true");
    window.history.pushState({}, "", "/employees");
    render(<App />);

    expect(await screen.findByRole("heading", { name: "관리자 권한이 필요합니다" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "직원 관리" })).not.toBeInTheDocument();

    window.history.pushState({}, "", "/reviews/fixture-review-3?team=marketing");
    render(<App />);
    expect(await screen.findByRole("heading", { name: "[법무]광고 문구 검토 보고서" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "진행 가능" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "보완 필요" })).not.toBeInTheDocument();
  });

  it("does not grant admin access from a query parameter in API mode", async () => {
    vi.stubEnv("VITE_ROLE_GATING", "true");
    vi.stubEnv("VITE_USE_FIXTURES", "false");
    window.history.pushState({}, "", "/employees?role=admin");
    render(<App />);

    expect(await screen.findByRole("heading", { name: "AdGuard AI" })).toBeInTheDocument();
  });

  it("keeps the existing legal default when gated review URLs omit a team", async () => {
    vi.stubEnv("VITE_ROLE_GATING", "true");
    window.history.pushState({}, "", "/reviews/fixture-review-3");
    render(<App />);

    expect(await screen.findByRole("heading", { name: "[법무]광고 문구 검토 보고서" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "진행 가능" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "보완 필요" })).toBeInTheDocument();
  });

  it("uses virtual data without rendering a demo-mode menu", async () => {
    window.history.pushState({}, "", "/reviews/fixture-review-3?demo=true");
    render(<App />);

    expect(await screen.findByRole("heading", { name: "[법무]광고 문구 검토 보고서" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "시연 모드" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "진행 가능" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "보완 필요" })).toBeInTheDocument();
  });

  it("enables fixture reports only through the explicit demo query", async () => {
    vi.stubEnv("VITE_USE_FIXTURES", "false");
    window.history.pushState({}, "", "/reviews?demo=true");
    render(<App />);

    expect(await screen.findByRole("heading", { name: "검토함" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "결과 보기" }).length).toBeGreaterThan(0);
  });

  it("keeps demo mode while opening a report detail", async () => {
    const user = userEvent.setup();
    vi.stubEnv("VITE_USE_FIXTURES", "false");
    window.history.pushState({}, "", "/reviews?demo=true");
    render(<App />);

    await user.click((await screen.findAllByRole("link", { name: "결과 보기" }))[0]);
    expect(await screen.findByRole("heading", { name: "[마케팅]광고 문구 검토 보고서" })).toBeInTheDocument();
  });
});
