import type { DataState } from "../../types/domain";
import type { NotificationFeed } from "../../types/domain";
import { Button } from "../ui/Button";
import { StateView } from "../ui/StateView";
import { NotificationEmptyState } from "./NotificationEmptyState";

interface NotificationPanelProps {
  state: DataState<NotificationFeed>;
  onMarkAllRead: () => void;
  onClose: () => void;
  recentOnly?: boolean;
  onNavigate?: (path: string) => void;
}

export function NotificationPanel({ state, onMarkAllRead, onClose, recentOnly = false, onNavigate }: NotificationPanelProps) {
  const cutoff = Date.now() - 7 * 24 * 60 * 60 * 1000;
  const notifications = state.status === "ready" ? state.data.notifications.filter((item) => !recentOnly || Date.parse(item.createdAt) >= cutoff) : [];
  return <aside className="notification-panel" aria-label="알림 패널"><div className="section-heading"><h2>알림</h2><Button variant="ghost" aria-label="알림 닫기" onClick={onClose}>닫기</Button></div>{state.status === "ready" ? notifications.length === 0 ? <div className="notification-empty"><strong>알림이 없습니다.</strong><p>검토 결과나 처리 결과가 나오면 알려드립니다.</p></div> : <><ul className="notification-list">{notifications.map((item) => <li key={item.id} className={item.read ? "notification-list__item" : "notification-list__item notification-list__item--new"}>{item.targetPath && onNavigate ? <button className="notification-list__link" type="button" onClick={() => onNavigate(item.targetPath!)}><strong>{item.title}</strong><span>{item.message}</span></button> : <><strong>{item.title}</strong><p>{item.message}</p></>}<small>{item.createdAt}</small></li>)}</ul><Button variant="secondary" onClick={onMarkAllRead}>모두 읽음 처리</Button></> : state.status === "empty" ? <NotificationEmptyState message={state.message} /> : <StateView state={state} />}</aside>;
}
