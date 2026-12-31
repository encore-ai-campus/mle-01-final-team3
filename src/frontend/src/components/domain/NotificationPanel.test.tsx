import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { NotificationPanel } from "./NotificationPanel";

describe("NotificationPanel", () => {
  it("clears all notifications with the trash button and keeps them hidden for that user", async () => {
    window.localStorage.clear();
    const onMarkAllRead = vi.fn();
    const notifications = [
      { id: "1", type: "RA_COMPLETED", title: "심의 완료", message: "새 결과", createdAt: "오늘", read: false },
      { id: "2", type: "LEGAL_OPINION_SENT", title: "검토 의견", message: "지난 의견", createdAt: "오늘", read: true },
    ];
    const { unmount } = render(<NotificationPanel state={{ status: "ready", data: { notifications } }} onMarkAllRead={onMarkAllRead} onClose={vi.fn()} clearKey="a@test.com" />);
    await userEvent.click(screen.getByRole("button", { name: "알림 비우기" }));
    expect(screen.getByText("알림이 없습니다.")).toBeInTheDocument();
    expect(onMarkAllRead).toHaveBeenCalledTimes(1); // 안 읽은 알림이 있어 종 숫자도 끈다
    expect(screen.queryByRole("button", { name: "알림 비우기" })).not.toBeInTheDocument();
    unmount();
    // 다시 열어도 숨겨져 있고, 새로 온 알림만 보인다
    render(<NotificationPanel state={{ status: "ready", data: { notifications: [...notifications, { id: "3", title: "새 알림", message: "방금 온 알림", createdAt: "오늘", read: false }] } }} onMarkAllRead={vi.fn()} onClose={vi.fn()} clearKey="a@test.com" />);
    expect(screen.queryByText("새 결과")).not.toBeInTheDocument();
    expect(screen.getByText("방금 온 알림")).toBeInTheDocument();
    window.localStorage.clear();
  });

  it("renders notifications and exposes mark-all-read", () => {
    render(<NotificationPanel state={{ status: "ready", data: { notifications: [{ id: "1", title: "새 알림", message: "확인", createdAt: "오늘", read: false }] } }} onMarkAllRead={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByRole("heading", { name: "알림" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "모두 읽음" })).toBeInTheDocument();
    expect(screen.getByText("확인")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "모두 읽음" })).toBeInTheDocument();
  });

  it("splits notifications into tabs by type and counts new ones per tab", async () => {
    const notifications = [
      { id: "1", type: "RA_COMPLETED", title: "심의 완료", message: "재심의 결과 적합입니다.", createdAt: "오늘", read: false },
      { id: "2", type: "LEGAL_OPINION_SENT", title: "검토 의견", message: "법무팀 검토 의견이 도착했습니다.", createdAt: "오늘", read: false },
      { id: "3", type: "LEGAL_OPINION_SENT", title: "검토 의견", message: "지난 의견", createdAt: "오늘", read: true },
      { id: "4", type: "PASSWORD_CHANGE_REQUIRED", title: "비밀번호 변경 필요", message: "비밀번호를 바꿔 주세요.", createdAt: "오늘", read: true },
    ];
    render(<NotificationPanel state={{ status: "ready", data: { notifications } }} onMarkAllRead={vi.fn()} onClose={vi.fn()} />);
    const tabs = screen.getByRole("tablist", { name: "알림 종류" });
    // 받은 종류만 탭이 된다 (마케팅이라 '검토 요청' 탭은 없다)
    expect(within(tabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["전체2", "심의·AI 추천1", "법무 의견1", "계정·업무"]);
    expect(within(tabs).getByRole("tab", { name: /전체/ })).toHaveAttribute("aria-selected", "true");
    await userEvent.click(within(tabs).getByRole("tab", { name: /법무 의견/ }));
    expect(screen.getByText("법무팀 검토 의견이 도착했습니다.")).toBeInTheDocument();
    expect(screen.getByText("지난 의견")).toBeInTheDocument();
    expect(screen.queryByText("재심의 결과 적합입니다.")).not.toBeInTheDocument();
    expect(screen.queryByText("비밀번호를 바꿔 주세요.")).not.toBeInTheDocument();
  });

  it("gives legal a 사내 규칙 tab for draft notifications", async () => {
    const notifications = [
      { id: "1", type: "SUBMISSION_RECEIVED", title: "검토 요청 접수", message: "새봄 녹즙 · 검토 요청", createdAt: "오늘", read: false },
      { id: "2", type: "RULE_DRAFT_READY", title: "사내 규칙 초안", message: "골드 홍삼 · 비슷한 의견이 모여 사내 규칙 초안이 만들어졌습니다.", createdAt: "오늘", read: false },
    ];
    render(<NotificationPanel state={{ status: "ready", data: { notifications } }} onMarkAllRead={vi.fn()} onClose={vi.fn()} />);
    const tabs = screen.getByRole("tablist", { name: "알림 종류" });
    expect(within(tabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["전체2", "검토 요청1", "사내 규칙1"]);
    await userEvent.click(within(tabs).getByRole("tab", { name: /사내 규칙/ }));
    expect(screen.getByText(/사내 규칙 초안이 만들어졌습니다/)).toBeInTheDocument();
    expect(screen.queryByText("새봄 녹즙 · 검토 요청")).not.toBeInTheDocument();
  });

  it("hides the tabs when every notification is the same kind", () => {
    const notifications = [1, 2].map((n) => ({ id: String(n), type: "SUBMISSION_RECEIVED", title: "검토 요청 접수", message: `요청 ${n}`, createdAt: "오늘", read: false }));
    render(<NotificationPanel state={{ status: "ready", data: { notifications } }} onMarkAllRead={vi.fn()} onClose={vi.fn()} />);
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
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
