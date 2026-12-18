import { Icon } from "../ui/Icon";
import { useEffect, useRef, useState } from "react";
import type { DataProvider } from "../../types/api";
import { withRouteContext } from "../../utils/routeContext";
import { countActionableReviews, type WorkDepartment } from "../../utils/workBadge";
import { NOTIFICATIONS_READ_ALL_EVENT } from "../../utils/notificationReadAll";

interface WorkBadgeProps {
  provider: DataProvider;
  department: WorkDepartment;
  currentPath: string;
  currentSearch: string;
  onNavigate: (path: string) => void;
  onOpen?: () => void;
}

export function WorkBadge({ provider, department, currentPath, currentSearch, onNavigate, onOpen }: WorkBadgeProps) {
  const [count, setCount] = useState<number | null>(null);
  const lastSummary = useRef<{ unreadCount: number; inbox: boolean } | null>(null);
  const inboxOpen = currentPath === "/reviews" || currentPath === "/legal-submissions";

  useEffect(() => {
    let active = true;
    setCount(null);
    if (provider.reviewFlow) {
      lastSummary.current = null;
      const refresh = () => { void provider.reviewFlow!.getNotificationSummary().then((summary) => {
        if (!active) return;
        const previous = lastSummary.current;
        if (inboxOpen && previous && (summary.unreadCount > previous.unreadCount || (!previous.inbox && summary.menuBadges.inbox))) {
          window.dispatchEvent(new Event("review-inbox-refresh"));
        }
        lastSummary.current = { unreadCount: summary.unreadCount, inbox: summary.menuBadges.inbox };
        setCount(summary.unreadCount);
      }).catch(() => {
        if (active) setCount(null);
      }); };
      refresh();
      const timer = window.setInterval(() => { if (document.visibilityState === "visible") refresh(); }, 30000);
      const onVisible = () => { if (document.visibilityState === "visible") refresh(); };
      document.addEventListener("visibilitychange", onVisible);
      const clearNow = () => { if (active) setCount(0); }; // [모두 읽음] 누르자마자 숫자를 없앤다
      window.addEventListener("notifications-changed", refresh);
      window.addEventListener(NOTIFICATIONS_READ_ALL_EVENT, clearNow);
      return () => { active = false; window.clearInterval(timer); document.removeEventListener("visibilitychange", onVisible); window.removeEventListener("notifications-changed", refresh); window.removeEventListener(NOTIFICATIONS_READ_ALL_EVENT, clearNow); };
    }
    void provider.listReviews({}).then((result) => {
      if (!active) return;
      setCount(result.status === "ready" ? countActionableReviews(result.data, department) : null);
    }).catch(() => {
      if (active) setCount(null);
    });
    return () => {
      active = false;
    };
  }, [currentPath, department, inboxOpen, provider]);

  const label = provider.reviewFlow
    ? count === null ? "알림 확인" : count === 0 ? "읽지 않은 알림 없음" : `읽지 않은 알림 ${count}건`
    : count === null ? "처리할 업무 확인" : count === 0 ? "처리할 업무 없음" : `처리할 업무 ${count}건`;
  const displayCount = count === null || count === 0 ? null : count >= 100 ? "99+" : String(count);
  const destination = withRouteContext(provider.reviewFlow ? "/notifications" : "/reviews", currentSearch);

  return (
    <button
      type="button"
      className="work-badge"
      aria-label={label}
      title={label}
      onClick={() => { if (onOpen) onOpen(); else onNavigate(destination); }}
    >
      <Icon name="bell" size={20} className="work-badge__icon" />
      {displayCount ? <span className="work-badge__count" aria-hidden="true">{displayCount}</span> : null}
      <span className="sr-only">{label}</span>
    </button>
  );
}
