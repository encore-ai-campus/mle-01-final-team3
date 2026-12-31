import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { UserRole } from "../../types/domain";
import type { WorkDepartment } from "../../utils/workBadge";
import { withRouteContext } from "../../utils/routeContext";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Icon, type IconName } from "../ui/Icon";

export interface ShellUser {
  name: string;
  department: string;
  role?: UserRole;
  email?: string;
}

interface SidebarProps {
  currentPath: string;
  currentSearch: string;
  user: ShellUser;
  open: boolean;
  onNavigate: (path: string) => void;
  onClose: () => void;
  onLogout?: () => void;
  inboxBadge?: boolean;
  apiMode?: boolean;
  workDepartment?: WorkDepartment;
}

interface NavigationItem {
  path: string;
  label: string;
  icon: IconName;
}

const navItems: NavigationItem[] = [
  { path: "/", label: "업무 현황", icon: "dashboard" },
  { path: "/checks/new", label: "검토하기", icon: "pencil" },
  { path: "/reviews", label: "검토함", icon: "inbox" },
  { path: "/legal-submissions", label: "검토함", icon: "inbox" },
  { path: "/library", label: "자료실", icon: "book" },
  { path: "/rules", label: "사내 규칙", icon: "shield" },
];

const employeeItems: NavigationItem[] = [
  { path: "/employees", label: "직원 목록", icon: "users" },
  { path: "/employees/new", label: "직원 등록", icon: "pencil" },
];

function SidebarLink({ item, active, currentSearch, onNavigate, onClose, className = "", badge = false }: { item: NavigationItem; active: boolean; currentSearch: string; onNavigate: (path: string) => void; onClose: () => void; className?: string; badge?: boolean }) {
  const href = withRouteContext(item.path, currentSearch);
  return (
    <a
      href={href}
      className={`sidebar__link ${className} ${active ? "sidebar__link--active" : ""}`}
      aria-current={active ? "page" : undefined}
      onClick={(event) => {
        event.preventDefault();
        onNavigate(href);
        onClose();
      }}
    >
      <Icon name={item.icon} />
      <span>{item.label}</span>
      {badge ? <span className="sidebar__badge" aria-label="새 검토함 알림" /> : null}
    </a>
  );
}

export function Sidebar({ currentPath, currentSearch, user, open, onNavigate, onClose, onLogout, inboxBadge = false, apiMode = false, workDepartment }: SidebarProps) {
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const [logoutOpen, setLogoutOpen] = useState(false);
  const accountButtonRef = useRef<HTMLButtonElement>(null);
  const accountMenuItemRefs = useRef<Array<HTMLAnchorElement | HTMLButtonElement | null>>([]);
  const isCurrent = (path: string) => path === "/" ? currentPath === path : currentPath === path || currentPath.startsWith(`${path}/`);
  const closeAccountMenu = () => setAccountMenuOpen(false);
  const openAccountMenu = () => setAccountMenuOpen(true);
  const navigateFromAccountMenu = (path: string) => {
    onNavigate(withRouteContext(path, currentSearch));
    closeAccountMenu();
    onClose();
  };
  const handleAccountMenuKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const items = accountMenuItemRefs.current.filter((item): item is HTMLAnchorElement | HTMLButtonElement => item !== null);
    const currentIndex = items.indexOf(document.activeElement as HTMLAnchorElement | HTMLButtonElement);
    if (event.key === "Escape") {
      event.preventDefault();
      closeAccountMenu();
      accountButtonRef.current?.focus();
      return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp" || event.key === "Home" || event.key === "End") {
      event.preventDefault();
      const nextIndex = event.key === "Home"
        ? 0
        : event.key === "End"
          ? items.length - 1
          : (currentIndex + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
      items[nextIndex]?.focus();
    }
  };

  useEffect(() => {
    if (accountMenuOpen) accountMenuItemRefs.current[0]?.focus();
  }, [accountMenuOpen]);

  return (
    <aside className={`sidebar ${open ? "sidebar--open" : ""}`} aria-label="사이드바">
      <nav className="sidebar__nav" aria-label="주요 메뉴" data-role={user.role === "admin" ? "admin" : "staff"}>
        {navItems.filter((item) => apiMode
          ? user.role !== "admin" && (workDepartment === "legal" ? ["/", "/legal-submissions", "/library", "/rules"].includes(item.path) : workDepartment === "marketing" && ["/", "/checks/new", "/reviews", "/rules"].includes(item.path))
          : workDepartment === "legal" ? ["/", "/legal-submissions", "/library", "/rules"].includes(item.path)
            : workDepartment === "marketing" ? ["/", "/checks/new", "/reviews", "/rules"].includes(item.path)
              : !["/legal-submissions", "/library"].includes(item.path) || user.role === "admin" || user.department === "법무팀").map((item) => <SidebarLink key={item.path} item={item} currentSearch={currentSearch} active={isCurrent(item.path)} onNavigate={onNavigate} onClose={onClose} badge={inboxBadge && (user.department === "법무팀" ? item.path === "/legal-submissions" : item.path === "/reviews")} />)}
        {user.role === "admin" ? <>
          <div className="sidebar__group" role="group" aria-label="직원 관리">
            <SidebarLink item={{ path: "/employees", label: "사용자·권한 관리", icon: "users" }} currentSearch={currentSearch} active={isCurrent("/employees")} onNavigate={onNavigate} onClose={onClose} />
            {!apiMode ? <div className="sidebar__submenu" aria-label="직원 관리 하위 메뉴">
              {employeeItems.map((item) => <SidebarLink key={item.path} item={item} currentSearch={currentSearch} active={item.path === "/employees" ? currentPath === "/employees" : isCurrent(item.path)} onNavigate={onNavigate} onClose={onClose} className="sidebar__link--nested" />)}
            </div> : null}
          </div>
        </> : null}
      </nav>
      <div className="sidebar__account">
        <button
          type="button"
          className={`sidebar__user ${currentPath === "/account" ? "sidebar__user--active" : ""}`}
          aria-label={`${user.name} 계정 메뉴`}
          aria-expanded={accountMenuOpen}
          aria-haspopup="menu"
          onClick={() => setAccountMenuOpen((value) => !value)}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown") {
              event.preventDefault();
              openAccountMenu();
            }
          }}
          ref={accountButtonRef}
        >
          <span className="avatar" aria-hidden="true">{user.name.slice(0, 1)}</span>
          <span>
            <strong>{user.name}</strong>
            <small>{user.email ?? user.department}</small>
          </span>
          <Icon name="chevronUp" size={16} strokeWidth={2} className="sidebar__user-chevron" />
        </button>
        {accountMenuOpen ? (
          <div className="sidebar__account-menu" role="menu" aria-label="계정 메뉴" onKeyDown={handleAccountMenuKeyDown}>
            <div className="sidebar__account-menu-head"><b>{user.name}</b><span>{user.email ?? user.department}</span></div>
            <a ref={(element) => { accountMenuItemRefs.current[0] = element; }} className="sidebar__account-menu-item" href={withRouteContext("/account", currentSearch)} role="menuitem" onClick={(event) => { event.preventDefault(); navigateFromAccountMenu("/account"); }}><Icon name="users" size={16} />마이페이지</a>
            <a ref={(element) => { accountMenuItemRefs.current[1] = element; }} className="sidebar__account-menu-item" href={withRouteContext("/privacy-policy", currentSearch)} role="menuitem" onClick={(event) => { event.preventDefault(); navigateFromAccountMenu("/privacy-policy"); }}><Icon name="shield" size={16} />개인정보보호방침</a>
            {onLogout ? <button ref={(element) => { accountMenuItemRefs.current[2] = element; }} type="button" className="sidebar__account-menu-item sidebar__account-menu-item--danger" role="menuitem" onClick={() => { closeAccountMenu(); setLogoutOpen(true); }}><Icon name="logout" size={16} />로그아웃</button> : null}
          </div>
        ) : null}
      </div>
      {/* 잘못 눌러 쓰던 의견이 날아가지 않게 한 번 묻는다 (12/23) */}
      {onLogout ? <Dialog open={logoutOpen} size="confirm" title="로그아웃 하시겠습니까?" description="작성 중인 내용은 저장되지 않습니다." onClose={() => setLogoutOpen(false)}>
        <div className="confirm-actions"><Button variant="secondary" onClick={() => setLogoutOpen(false)}>취소</Button><Button onClick={() => { setLogoutOpen(false); onLogout(); }}>로그아웃</Button></div>
      </Dialog> : null}
    </aside>
  );
}

export function SidebarOverlay({ children }: { children?: ReactNode }) {
  return <>{children}</>;
}
