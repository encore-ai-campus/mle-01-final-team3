import { useEffect, useRef, useState, type ReactNode } from "react";
import type { DataProvider } from "../../types/api";
import type { WorkDepartment } from "../../utils/workBadge";
import type { DataState, NotificationFeed } from "../../types/domain";
import { withRouteContext } from "../../utils/routeContext";
import { NotificationPanel } from "../domain/NotificationPanel";
import { Sidebar, type ShellUser } from "./Sidebar";
import { WorkBadge } from "./WorkBadge";
import { Icon } from "../ui/Icon";
import { clearNotificationsOptimistically, markAllReadOptimistically } from "../../utils/notificationReadAll";

interface AppShellProps {
  children: ReactNode;
  currentPath: string;
  currentSearch?: string;
  user: ShellUser;
  onNavigate: (path: string) => void;
  onLogout?: () => void;
  provider?: DataProvider;
  workDepartment?: WorkDepartment;
  apiMode?: boolean;
}

export function AppShell({ children, currentPath, currentSearch = "", user, onNavigate, onLogout, provider, workDepartment, apiMode = false }: AppShellProps) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [inboxBadge, setInboxBadge] = useState(false);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [notificationState, setNotificationState] = useState<DataState<NotificationFeed>>({ status: "loading" });
  const bellRef = useRef<HTMLSpanElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  // 알림 창 밖을 누르면 닫는다. 종은 스스로 여닫으므로 빼고 (빼지 않으면 닫혔다 바로 다시 열린다)
  useEffect(() => {
    if (!notificationsOpen) return;
    const onDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (popoverRef.current?.contains(target) || bellRef.current?.contains(target)) return;
      setNotificationsOpen(false);
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [notificationsOpen]);
  const openNotifications = () => {
    if (notificationsOpen) { setNotificationsOpen(false); return; }
    setNotificationsOpen(true);
    setNotificationState({ status: "loading" });
    if (provider) void provider.listNotifications(true).then(setNotificationState).catch(() => setNotificationState({ status: "error", error: { kind: "unknown", message: "알림을 불러오지 못했습니다." } }));
    else setNotificationState({ status: "not-configured", message: "알림을 불러올 수 없습니다." });
  };
  const markNotificationsRead = () => markAllReadOptimistically(provider, notificationState, setNotificationState, true);
  const clearNotifications = provider?.clearNotifications ? () => clearNotificationsOptimistically(provider, notificationState, setNotificationState) : undefined;
  const locationLabel = currentPath === "/" ? "업무 현황" : currentPath.startsWith("/legal-submissions/") ? "검토 보고서" : currentPath.startsWith("/reviews/") ? "보고서 확인" : currentPath.startsWith("/legal-submissions") || currentPath.startsWith("/reviews") ? "검토함" : currentPath.startsWith("/checks") ? "검토하기" : currentPath.startsWith("/employees") ? "사용자·권한 관리" : currentPath.startsWith("/account") ? "마이페이지" : currentPath.startsWith("/rules") ? "사내 규칙" : currentPath.startsWith("/library") ? "자료실" : currentPath.startsWith("/notifications") ? "알림" : currentPath.startsWith("/privacy-policy") ? "개인정보보호방침" : "업무";

  useEffect(() => {
    const flow = provider?.reviewFlow;
    if (!flow) return;
    let active = true;
    const enteringInbox = (workDepartment === "legal" && currentPath === "/legal-submissions") || (workDepartment === "marketing" && currentPath === "/reviews");
    const request = enteringInbox ? flow.markMenuSeen("INBOX") : flow.getNotificationSummary();
    void request.then((summary) => { if (active) setInboxBadge(summary.menuBadges.inbox); }).catch(() => undefined);
    return () => { active = false; };
  }, [provider, workDepartment, currentPath]);

  return (
    <div className="shell">
      <button
        type="button"
        className="shell__menu-button"
        aria-label={sidebarOpen ? "메뉴 닫기" : "메뉴 열기"}
        aria-expanded={sidebarOpen}
        onClick={() => setSidebarOpen((value) => !value)}
      >
        <span aria-hidden="true">☰</span>
      </button>
      {sidebarOpen ? (
        <button type="button" className="shell__backdrop" aria-label="배경 닫기" onClick={() => setSidebarOpen(false)} />
      ) : null}
      <header className="shell__header">
        <a className="shell__brand" href={withRouteContext("/", currentSearch)} aria-label="CoSafy 홈으로" onClick={(event) => { event.preventDefault(); onNavigate(withRouteContext("/", currentSearch)); }}><img src="/logo-full-light.svg" alt="" height="33" /><span className="sr-only">CoSafy</span></a>
        <span className="shell__breadcrumb">{user.department} / <b>{locationLabel}</b></span>
        <div className="shell__header-actions">
          {user.role === "admin" ? null : <span ref={bellRef} className="shell__bell">{provider && workDepartment ? <WorkBadge provider={provider} department={workDepartment} currentPath={currentPath} currentSearch={currentSearch} onNavigate={onNavigate} onOpen={openNotifications} /> : <button type="button" className="work-badge" aria-label="알림 열기" onClick={openNotifications}><Icon name="bell" size={20} /></button>}</span>}
          <button type="button" className="shell__home" aria-label="홈" onClick={() => onNavigate(withRouteContext("/", currentSearch))}><Icon name="home" size={20} /></button>
        </div>
        {notificationsOpen ? <div ref={popoverRef} className="shell__notification-popover"><NotificationPanel state={notificationState} department={workDepartment} onClear={clearNotifications} recentOnly onMarkAllRead={markNotificationsRead} onClose={() => setNotificationsOpen(false)} onNavigate={(path) => { setNotificationsOpen(false); onNavigate(withRouteContext(path, currentSearch)); }} /></div> : null}
      </header>
      <Sidebar
        currentPath={currentPath}
        currentSearch={currentSearch}
        user={user}
        open={sidebarOpen}
        onNavigate={onNavigate}
        onClose={() => setSidebarOpen(false)}
        onLogout={onLogout}
        inboxBadge={inboxBadge}
        apiMode={apiMode}
        workDepartment={workDepartment}
      />
      <div className="shell__content">
        <main className="shell__main">{children}</main>
      </div>
    </div>
  );
}
