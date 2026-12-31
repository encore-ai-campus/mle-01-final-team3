import { describe, expect, it, vi } from "vitest";
import type { DataProvider } from "../types/api";
import type { DataState, NotificationFeed } from "../types/domain";
import { clearNotificationsOptimistically, markAllReadOptimistically, NOTIFICATIONS_READ_ALL_EVENT } from "./notificationReadAll";

const feed: DataState<NotificationFeed> = { status: "ready", data: { notifications: [
  { id: "n1", title: "a", message: "a", createdAt: "2026-12-18T10:00:00+09:00", read: false },
  { id: "n2", title: "b", message: "b", createdAt: "2026-12-18T09:00:00+09:00", read: true },
] } };

describe("markAllReadOptimistically", () => {
  it("서버 응답 전에 화면과 종 숫자를 먼저 바꾸고, 끝나면 서버 값으로 맞춘다", async () => {
    let finish!: (value: DataState<NotificationFeed>) => void;
    const provider = { markNotificationsRead: vi.fn(() => new Promise((resolve) => { finish = resolve; })) } as unknown as DataProvider;
    const setState = vi.fn();
    const events: string[] = [];
    const listen = (event: Event) => events.push(event.type);
    window.addEventListener(NOTIFICATIONS_READ_ALL_EVENT, listen);
    window.addEventListener("notifications-changed", listen);

    markAllReadOptimistically(provider, feed, setState, true);
    expect(setState).toHaveBeenCalledTimes(1);
    expect(setState.mock.calls[0][0].data.notifications.every((item: { read: boolean }) => item.read)).toBe(true);
    expect(events).toEqual([NOTIFICATIONS_READ_ALL_EVENT]);
    expect(provider.markNotificationsRead).toHaveBeenCalledWith(true);

    const server: DataState<NotificationFeed> = { status: "ready", data: { notifications: [] } };
    finish(server);
    await vi.waitFor(() => expect(events).toEqual([NOTIFICATIONS_READ_ALL_EVENT, "notifications-changed"]));
    expect(setState).toHaveBeenLastCalledWith(server);
    window.removeEventListener(NOTIFICATIONS_READ_ALL_EVENT, listen);
    window.removeEventListener("notifications-changed", listen);
  });

  it("서버가 실패하면 원래대로 되돌린다", async () => {
    const provider = { markNotificationsRead: vi.fn().mockRejectedValue(new Error("x")) } as unknown as DataProvider;
    const setState = vi.fn();
    markAllReadOptimistically(provider, feed, setState);
    await vi.waitFor(() => expect(setState).toHaveBeenLastCalledWith(feed));
  });
});

describe("clearNotificationsOptimistically (12/31 알림 비우기)", () => {
  it("화면 목록을 먼저 비우고 서버에서 지운다", async () => {
    const provider = { clearNotifications: vi.fn().mockResolvedValue({ status: "ready", data: { notifications: [] } }) } as unknown as DataProvider;
    const setState = vi.fn();
    clearNotificationsOptimistically(provider, feed, setState);
    expect(setState).toHaveBeenCalledWith({ status: "ready", data: { notifications: [] } });
    await vi.waitFor(() => expect(provider.clearNotifications).toHaveBeenCalledTimes(1));
    expect(setState).toHaveBeenCalledTimes(1);
  });

  it("서버에서 지우지 못하면 원래 목록으로 되돌린다", async () => {
    const provider = { clearNotifications: vi.fn().mockRejectedValue(new Error("fail")) } as unknown as DataProvider;
    const setState = vi.fn();
    clearNotificationsOptimistically(provider, feed, setState);
    await vi.waitFor(() => expect(setState).toHaveBeenLastCalledWith(feed));
  });
});
