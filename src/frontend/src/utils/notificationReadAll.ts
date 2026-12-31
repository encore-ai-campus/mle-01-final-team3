import type { DataProvider } from "../types/api";
import type { DataState, NotificationFeed } from "../types/domain";

/** 종 아이콘 숫자를 바로 0으로 만들 때 쓰는 이벤트 (WorkBadge가 듣는다) */
export const NOTIFICATIONS_READ_ALL_EVENT = "notifications-read-all";

/**
 * [모두 읽음]: 화면에서 먼저 모두 읽음으로 바꾸고, 서버에는 뒤에서 보낸다.
 * 서버 왕복(터널)이 길어 응답을 기다리면 1~2초 멈춘 것처럼 보이기 때문이다. 실패하면 원래대로 되돌린다.
 */
export function markAllReadOptimistically(
  provider: DataProvider | undefined,
  current: DataState<NotificationFeed>,
  setState: (next: DataState<NotificationFeed>) => void,
  recentOnly = false,
): void {
  if (!provider) return;
  if (current.status === "ready") {
    setState({ status: "ready", data: { ...current.data, notifications: current.data.notifications.map((item) => ({ ...item, read: true })) } });
  }
  window.dispatchEvent(new Event(NOTIFICATIONS_READ_ALL_EVENT));
  void provider.markNotificationsRead(recentOnly).then((result) => {
    if (result.status === "ready") setState(result);
    else setState(current);
  }).catch(() => setState(current)).finally(() => {
    window.dispatchEvent(new Event("notifications-changed")); // 숫자를 서버 값으로 다시 맞춘다
  });
}

/**
 * [알림 비우기] (12/31): 화면에서 먼저 목록을 비우고, 서버에서 내 알림을 전부 지운다.
 * 실패하면 원래 목록으로 되돌린다. 종 숫자는 바로 0으로 만들고, 끝나면 서버 값으로 다시 맞춘다.
 */
export function clearNotificationsOptimistically(
  provider: DataProvider | undefined,
  current: DataState<NotificationFeed>,
  setState: (next: DataState<NotificationFeed>) => void,
): void {
  if (!provider?.clearNotifications) return;
  if (current.status === "ready") setState({ status: "ready", data: { ...current.data, notifications: [] } });
  window.dispatchEvent(new Event(NOTIFICATIONS_READ_ALL_EVENT));
  void provider.clearNotifications().then((result) => {
    if (result.status === "error" || result.status === "not-configured") setState(current);
  }).catch(() => setState(current)).finally(() => {
    window.dispatchEvent(new Event("notifications-changed"));
  });
}
