import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "./AppShell";
import type { DataProvider } from "../../types/api";

describe("AppShell", () => {
  it("places the global header above the sidebar and content", () => {
    const provider = { reviewFlow: { markMenuSeen: vi.fn().mockResolvedValue({ unreadCount: 0, menuBadges: { inbox: false, sentList: false } }), getNotificationSummary: vi.fn().mockResolvedValue({ unreadCount: 0, menuBadges: { inbox: false, sentList: false } }) } } as unknown as DataProvider;
    const { container } = render(<AppShell currentPath="/legal-submissions" user={{ name: "법무", department: "법무팀", role: "reviewer" }} onNavigate={vi.fn()} provider={provider} workDepartment="legal" apiMode><p>본문</p></AppShell>);
    const header = container.querySelector(".shell__header");
    expect(header).toHaveTextContent("CoSafy");
    expect(header).toHaveTextContent("법무팀 / 검토함");
    expect(header?.nextElementSibling).toHaveClass("sidebar");
    expect(header?.nextElementSibling?.nextElementSibling).toHaveClass("shell__content");
    expect(screen.getByRole("link", { name: "검토함" })).toHaveAttribute("href", "/legal-submissions");
    expect(screen.queryByRole("link", { name: "법무 검토" })).not.toBeInTheDocument();
  });
  it("shows a single legal inbox menu in fixture legal mode", () => {
    render(<AppShell currentPath="/legal-submissions" user={{ name: "법무", department: "법무팀", role: "reviewer" }} onNavigate={vi.fn()} workDepartment="legal"><p>본문</p></AppShell>);
    expect(screen.getAllByRole("link", { name: "검토함" })).toHaveLength(1);
    expect(screen.getByRole("link", { name: "검토함" })).toHaveAttribute("href", "/legal-submissions");
  });
  it("opens recent notifications from the top bar and routes to their report", async () => {
    const onNavigate = vi.fn();
    const provider = {
      listReviews: vi.fn().mockResolvedValue({ status: "ready", data: [] }),
      listNotifications: vi.fn().mockResolvedValue({ status: "ready", data: { notifications: [
        { id: "recent", title: "검토 요청", message: "새 요청", createdAt: new Date().toISOString(), read: false, targetPath: "/legal-submissions/sub_001" },
        { id: "old", title: "오래된 알림", message: "지난 요청", createdAt: "2020-01-01T00:00:00Z", read: true },
      ] } }),
    } as unknown as DataProvider;
    render(<AppShell currentPath="/" user={{ name: "법무 담당", department: "legal", role: "reviewer" }} onNavigate={onNavigate} provider={provider} workDepartment="legal"><p>본문</p></AppShell>);
    await userEvent.setup().click(await screen.findByRole("button", { name: "처리할 업무 없음" }));
    expect(await screen.findByText("새 요청")).toBeInTheDocument();
    expect(provider.listNotifications).toHaveBeenCalledWith(true);
    expect(screen.queryByText("오래된 알림")).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: /검토 요청 새 요청/ }));
    expect(onNavigate).toHaveBeenCalledWith("/legal-submissions/sub_001");
  });
  it("closes the notification panel when clicking outside it, but not inside or on the bell", async () => {
    const user = userEvent.setup();
    render(<AppShell currentPath="/" user={{ name: "마케팅", department: "마케팅팀", role: "reviewer" }} onNavigate={vi.fn()}><p>본문</p></AppShell>);
    await user.click(screen.getByRole("button", { name: "알림 열기" }));
    const panel = screen.getByRole("complementary", { name: "알림 패널" });
    await user.click(panel); // 창 안을 눌러도 그대로
    expect(screen.getByRole("complementary", { name: "알림 패널" })).toBeInTheDocument();
    await user.click(screen.getByText("본문")); // 창 밖을 누르면 닫힌다
    expect(screen.queryByRole("complementary", { name: "알림 패널" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "알림 열기" }));
    await user.click(screen.getByRole("button", { name: "알림 열기" })); // 종은 전처럼 여닫는다
    expect(screen.queryByRole("complementary", { name: "알림 패널" })).not.toBeInTheDocument();
  });
  it("marks the legal inbox menu seen when its list is opened in API mode", () => {
    const markMenuSeen = vi.fn().mockResolvedValue({ unreadCount: 2, menuBadges: { inbox: false, sentList: false } });
    const provider = { reviewFlow: { markMenuSeen, getNotificationSummary: vi.fn().mockResolvedValue({ unreadCount: 2, menuBadges: { inbox: true, sentList: false } }) } } as unknown as DataProvider;
    render(<AppShell currentPath="/legal-submissions" user={{ name: "법무 담당", department: "법무팀", role: "reviewer" }} onNavigate={vi.fn()} provider={provider} workDepartment="legal"><p>본문</p></AppShell>);
    expect(markMenuSeen).toHaveBeenCalledWith("INBOX");
  });
  it("puts 사내 규칙 in the sidebar for both legal and marketing (outside the library)", () => {
    const view = render(<AppShell currentPath="/rules" user={{ name: "법무 담당", department: "법무팀", role: "reviewer" }} onNavigate={vi.fn()} workDepartment="legal"><p>본문</p></AppShell>);
    expect(screen.getByRole("link", { name: "사내 규칙" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("사내 규칙", { selector: "header *" })).toBeInTheDocument(); // 위쪽 경로 "법무팀 / 사내 규칙"
    expect(screen.getByRole("link", { name: "자료실" })).toBeInTheDocument();
    view.unmount();
    render(<AppShell currentPath="/reviews" user={{ name: "마케팅 담당", department: "마케팅팀", role: "reviewer" }} onNavigate={vi.fn()} workDepartment="marketing"><p>본문</p></AppShell>);
    expect(screen.getByRole("link", { name: "사내 규칙" })).toHaveAttribute("href", "/rules");
    expect(screen.queryByRole("link", { name: "자료실" })).not.toBeInTheDocument(); // 법령 원문 검색·사례 모아보기는 법무만
  });
  it("shows the inbox badge from the backend summary", async () => {
    const provider = { reviewFlow: { getNotificationSummary: vi.fn().mockResolvedValue({ unreadCount: 1, menuBadges: { inbox: true, sentList: false } }) } } as unknown as DataProvider;
    render(<AppShell currentPath="/" user={{ name: "법무 담당", department: "법무팀", role: "reviewer" }} onNavigate={vi.fn()} provider={provider} workDepartment="legal"><p>본문</p></AppShell>);
    await waitFor(() => expect(screen.getByLabelText("새 검토함 알림")).toBeInTheDocument());
  });
  it("renders navigation labels and current route state", () => {
    render(
      <AppShell
        currentPath="/reviews"
        user={{ name: "담당자", department: "legal", role: "reviewer" }}
        onNavigate={vi.fn()}
      >
        <p>본문</p>
      </AppShell>,
    );

    expect(screen.getByRole("navigation", { name: "주요 메뉴" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "검토함" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "검토하기" })).toHaveAttribute("href", "/checks/new");
    expect(screen.queryByRole("link", { name: "진행 상황" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "마이페이지" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "담당자 계정 메뉴" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("main")).toHaveTextContent("본문");
  });

  it("opens the account menu above the user area and keeps its actions accessible", async () => {
    const user = userEvent.setup();
    const onLogout = vi.fn();
    render(
      <AppShell
        currentPath="/"
        currentSearch="?demo=true"
        user={{ name: "담당자", department: "legal", role: "reviewer" }}
        onNavigate={vi.fn()}
        onLogout={onLogout}
      >
        <p>본문</p>
      </AppShell>,
    );

    expect(screen.queryByRole("menu", { name: "계정 메뉴" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "담당자 계정 메뉴" }));

    expect(screen.getByRole("menu", { name: "계정 메뉴" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "마이페이지" })).toHaveAttribute("href", "/account?demo=true");
    expect(screen.getByRole("menuitem", { name: "개인정보보호방침" })).toHaveAttribute("href", "/privacy-policy?demo=true");

    await user.click(screen.getByRole("menuitem", { name: "로그아웃" }));
    expect(screen.queryByRole("menu", { name: "계정 메뉴" })).not.toBeInTheDocument();
    // 한 번 더 묻는다: 취소하면 그대로, 확인하면 로그아웃
    const confirm = screen.getByRole("dialog", { name: "로그아웃 하시겠습니까?" });
    await user.click(within(confirm).getByRole("button", { name: "취소" }));
    expect(onLogout).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "담당자 계정 메뉴" }));
    await user.click(screen.getByRole("menuitem", { name: "로그아웃" }));
    await user.click(within(screen.getByRole("dialog", { name: "로그아웃 하시겠습니까?" })).getByRole("button", { name: "로그아웃" }));
    expect(onLogout).toHaveBeenCalledOnce();
  });

  it("supports keyboard navigation and returns focus to the account button on escape", async () => {
    const user = userEvent.setup();
    render(
      <AppShell
        currentPath="/"
        user={{ name: "담당자", department: "legal", role: "reviewer" }}
        onNavigate={vi.fn()}
        onLogout={vi.fn()}
      >
        <p>본문</p>
      </AppShell>,
    );

    const accountButton = screen.getByRole("button", { name: "담당자 계정 메뉴" });
    await user.click(accountButton);
    const accountItem = screen.getByRole("menuitem", { name: "마이페이지" });
    const privacyItem = screen.getByRole("menuitem", { name: "개인정보보호방침" });
    const logoutItem = screen.getByRole("menuitem", { name: "로그아웃" });

    expect(accountItem).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(privacyItem).toHaveFocus();
    await user.keyboard("{End}");
    expect(logoutItem).toHaveFocus();
    await user.keyboard("{Home}");
    expect(accountItem).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu", { name: "계정 메뉴" })).not.toBeInTheDocument();
    expect(accountButton).toHaveFocus();
  });

  it("shows employee management only for an admin", () => {
    render(
      <AppShell
        currentPath="/workflow"
        user={{ name: "관리자", department: "관리자", role: "admin" }}
        onNavigate={vi.fn()}
      >
        <p>본문</p>
      </AppShell>,
    );

    expect(screen.queryByRole("link", { name: "업무 흐름 시각화" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "사용자·권한 관리" })).toHaveAttribute("href", "/employees");
    expect(screen.getByRole("link", { name: "직원 목록" })).toHaveAttribute("href", "/employees");
    expect(screen.getByRole("link", { name: "직원 등록" })).toHaveAttribute("href", "/employees/new");
  });

  it("does not render a demo-mode menu in the shell", () => {
    render(
      <AppShell
        currentPath="/"
        user={{ name: "담당자", department: "legal", role: "reviewer" }}
        onNavigate={vi.fn()}
      >
        <p>본문</p>
      </AppShell>,
    );

    expect(screen.queryByRole("region", { name: "시연 모드" })).not.toBeInTheDocument();
  });

  it("hides employee navigation from non-admin users", () => {
    render(
      <AppShell
        currentPath="/"
        user={{ name: "담당자", department: "legal", role: "reviewer" }}
        onNavigate={vi.fn()}
      >
        <p>본문</p>
      </AppShell>,
    );

    expect(screen.queryByRole("link", { name: "사용자·권한 관리" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "직원 목록" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "직원 등록" })).not.toBeInTheDocument();
  });

  it("opens and closes the mobile navigation with an accessible button", async () => {
    const user = userEvent.setup();
    render(
      <AppShell
        currentPath="/"
        user={{ name: "담당자", department: "legal", role: "reviewer" }}
        onNavigate={vi.fn()}
      >
        <p>본문</p>
      </AppShell>,
    );

    const menuButton = screen.getByRole("button", { name: "메뉴 열기" });
    await user.click(menuButton);
    expect(screen.getByRole("button", { name: "메뉴 닫기" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "메뉴 닫기" }));
    expect(screen.getByRole("button", { name: "메뉴 열기" })).toBeInTheDocument();
  });

  it("shows employee list and registration links with route-specific active state for admins", () => {
    const { rerender } = render(
      <AppShell
        currentPath="/employees"
        user={{ name: "관리자", department: "관리자", role: "admin" }}
        onNavigate={vi.fn()}
      >
        <p>본문</p>
      </AppShell>,
    );

    expect(screen.getByRole("link", { name: "사용자·권한 관리" })).toHaveAttribute("href", "/employees");
    expect(screen.getByRole("group", { name: "직원 관리" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "직원 목록" })).toHaveAttribute("href", "/employees");
    expect(screen.getByRole("link", { name: "직원 등록" })).toHaveAttribute("href", "/employees/new");
    expect(screen.getByRole("link", { name: "직원 목록" })).toHaveAttribute("aria-current", "page");

    rerender(
      <AppShell
        currentPath="/employees/new"
        user={{ name: "관리자", department: "관리자", role: "admin" }}
        onNavigate={vi.fn()}
      >
        <p>본문</p>
      </AppShell>,
    );

    expect(screen.getByRole("link", { name: "사용자·권한 관리" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "직원 등록" })).toHaveAttribute("aria-current", "page");
  });

  it("preserves demo and admin context in sidebar links", () => {
    render(
      <AppShell
        currentPath="/employees"
        currentSearch="?demo=true&role=admin"
        user={{ name: "관리자", department: "관리자", role: "admin" }}
        onNavigate={vi.fn()}
      >
        <p>본문</p>
      </AppShell>,
    );

    expect(screen.getByRole("link", { name: "직원 등록" })).toHaveAttribute("href", "/employees/new?demo=true&role=admin");
  });

  it("navigates to employee registration and closes the mobile admin menu", async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    render(
      <AppShell
        currentPath="/"
        user={{ name: "관리자", department: "관리자", role: "admin" }}
        onNavigate={onNavigate}
      >
        <p>본문</p>
      </AppShell>,
    );

    await user.click(screen.getByRole("button", { name: "메뉴 열기" }));
    await user.click(screen.getByRole("link", { name: "직원 등록" }));

    expect(onNavigate).toHaveBeenCalledWith("/employees/new");
    expect(screen.getByRole("button", { name: "메뉴 열기" })).toBeInTheDocument();
  });
});
