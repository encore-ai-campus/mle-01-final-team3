import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { NotificationPanel } from "./NotificationPanel";

describe("NotificationPanel", () => {
  it("renders notifications and exposes mark-all-read", () => {
    render(<NotificationPanel state={{ status: "ready", data: { notifications: [{ id: "1", title: "새 알림", message: "확인", createdAt: "오늘", read: false }] } }} onMarkAllRead={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByRole("heading", { name: "알림" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "모두 읽음" })).toBeInTheDocument();
    expect(screen.getByText("확인")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "모두 읽음" })).toBeInTheDocument();
  });

  it("renders an empty notification state", () => {
    render(<NotificationPanel state={{ status: "empty", message: "새로운 알림이 없습니다." }} onMarkAllRead={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getAllByText("새로운 알림이 없습니다.").length).toBeGreaterThan(0);
  });
});

describe("formatNotificationTime", () => {
  const now = new Date(2026, 11, 11, 12, 0).getTime();
  it("uses relative and dotted dates like the design", async () => {
    const { formatNotificationTime } = await import("../../utils/notificationTime");
    expect(formatNotificationTime(new Date(2026, 11, 11, 11, 55).toISOString(), now)).toBe("5분 전");
    expect(formatNotificationTime(new Date(2026, 11, 11, 10, 0).toISOString(), now)).toBe("2시간 전");
    expect(formatNotificationTime(new Date(2026, 11, 10, 15, 2).toISOString(), now)).toBe("어제 15:02");
    expect(formatNotificationTime(new Date(2026, 10, 18, 9, 0).toISOString(), now)).toBe("2026.11.18");
    expect(formatNotificationTime("오늘", now)).toBe("오늘");
  });
});
