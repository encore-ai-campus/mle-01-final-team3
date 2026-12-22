import { useEffect } from "react";
import type { DataState, Notification, NotificationFeed } from "../../types/domain";
import { StateView } from "../ui/StateView";
import { NotificationEmptyState } from "./NotificationEmptyState";
import { formatNotificationTime } from "../../utils/notificationTime";

interface NotificationPanelProps {
  state: DataState<NotificationFeed>;
  onMarkAllRead: () => void;
  onClose: () => void;
  recentOnly?: boolean;
  onNavigate?: (path: string) => void;
}

// 시안: 법무 의견 계열은 갈색, 심의 결과 계열은 파랑
function typeColor(title: string): string {
  return /의견|법무|접수|재지정/.test(title) ? "#8A4B06" : "#1F4E8C";
}

export function NotificationPanel({ state, onMarkAllRead, onClose, recentOnly = false, onNavigate }: NotificationPanelProps) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const cutoff = Date.now() - 7 * 24 * 60 * 60 * 1000;
  const notifications = state.status === "ready" ? state.data.notifications.filter((item) => !recentOnly || Number.isNaN(Date.parse(item.createdAt)) || Date.parse(item.createdAt) >= cutoff) : [];
  const unread = notifications.filter((item) => !item.read);
  const read = notifications.filter((item) => item.read);

  const renderItem = (item: Notification) => {
    const body = <><span className="nitem__type" style={{ color: typeColor(item.title) }}>{item.title}</span><span className="nitem__msg">{item.message}</span><span className="nitem__time">{formatNotificationTime(item.createdAt)}</span></>;
    const className = `nitem ${item.read ? "nitem--read" : "nitem--unread"}`;
    return <li key={item.id}>{item.targetPath && onNavigate ? <button aria-label={`${item.title} ${item.message} ${formatNotificationTime(item.createdAt)}`} className={className} type="button" onClick={() => onNavigate(item.targetPath!)}>{body}</button> : <div className={className}>{body}</div>}</li>;
  };

  return <aside className="notification-panel npanel" aria-label="알림 패널">
    <div className="npanel__head"><h2>알림</h2>{state.status === "ready" && unread.length > 0 ? <button type="button" className="button button--secondary button--compact" onClick={onMarkAllRead}>모두 읽음</button> : null}</div>
    {state.status === "ready"
      ? notifications.length === 0
        ? <div className="npanel__empty"><strong>알림이 없습니다.</strong><p>검토 결과나 처리 결과가 나오면 알려드립니다.</p></div>
        : <>
          {unread.length > 0 ? <><div className="npanel__group">새 알림</div><ul className="npanel__list">{unread.map(renderItem)}</ul></> : null}
          {read.length > 0 ? <><div className="npanel__group">지난 알림</div><ul className="npanel__list">{read.map(renderItem)}</ul></> : null}
        </>
      : state.status === "empty" ? <div className="npanel__empty"><NotificationEmptyState message={state.message} /></div> : <div className="npanel__empty"><StateView state={state} /></div>}
  </aside>;
}
