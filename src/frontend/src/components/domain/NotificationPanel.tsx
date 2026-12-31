import { useEffect, useState } from "react";
import type { DataState, Notification, NotificationFeed } from "../../types/domain";
import { StateView } from "../ui/StateView";
import { NotificationEmptyState } from "./NotificationEmptyState";
import { formatNotificationTime } from "../../utils/notificationTime";
import { Icon } from "../ui/Icon";

interface NotificationPanelProps {
  state: DataState<NotificationFeed>;
  onMarkAllRead: () => void;
  onClose: () => void;
  recentOnly?: boolean;
  onNavigate?: (path: string) => void;
  /** 팀마다 빈 화면 설명이 다르다 (12/24) */
  department?: "marketing" | "legal";
  /** [알림 비우기] 내 알림을 DB에서 전부 지운다 (12/31). 없으면 휴지통 버튼을 숨긴다 */
  onClear?: () => void;
}

// 시안: 법무 의견 계열은 갈색, 심의 결과 계열은 파랑
function typeColor(title: string): string {
  return /의견|법무|접수|재지정/.test(title) ? "#8A4B06" : "#1F4E8C";
}

/** 알림 탭 (12/22 멘토링: 알림을 종류별로 나눠 보기). 창 너비 400px에 한 줄로 들어가게 짧은 이름을 쓴다 (12/31). 백엔드 알림 종류 → 탭. 종류가 없는 가짜 데이터는 제목으로 고른다 */
const TABS = [
  { key: "review", label: "심의", types: ["RA_COMPLETED", "RA_SUGGESTED", "RUN_RETRIED", "REVIEW_CLOSED"] },
  { key: "opinion", label: "의견", types: ["LEGAL_OPINION_SENT"] },
  { key: "request", label: "요청", types: ["SUBMISSION_RECEIVED", "LEGAL_REASSIGN_NEEDED"] },
  { key: "rules", label: "규칙", types: ["RULE_DRAFT_READY"] },
  { key: "account", label: "계정", types: ["WORK_HANDED_OVER", "PASSWORD_CHANGE_REQUIRED"] },
] as const;
type TabKey = (typeof TABS)[number]["key"] | "all";
function tabOf(item: Notification): TabKey {
  const byType = TABS.find((tab) => (tab.types as readonly string[]).includes(item.type ?? ""));
  if (byType) return byType.key;
  if (/사내 규칙/.test(item.title)) return "rules";
  if (/의견/.test(item.title)) return "opinion";
  if (/접수|재지정/.test(item.title)) return "request";
  if (/비밀번호|이관|넘겨/.test(item.title + item.message)) return "account";
  return "review";
}

export function NotificationPanel({ state, onMarkAllRead, onClose, recentOnly = false, onNavigate, department, onClear }: NotificationPanelProps) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const [tab, setTab] = useState<TabKey>("all");
  const cutoff = Date.now() - 7 * 24 * 60 * 60 * 1000;
  const recent = state.status === "ready" ? state.data.notifications.filter((item) => !recentOnly || Number.isNaN(Date.parse(item.createdAt)) || Date.parse(item.createdAt) >= cutoff) : [];
  // 받은 알림에 있는 종류만 탭으로 보여 준다 (마케팅·법무가 받는 종류가 달라 역할마다 탭이 다르다). 한 종류뿐이면 탭을 숨긴다
  const tabs = TABS.filter((item) => recent.some((notification) => tabOf(notification) === item.key));
  const current = tabs.some((item) => item.key === tab) ? tab : "all";
  const notifications = current === "all" ? recent : recent.filter((item) => tabOf(item) === current);
  const unread = notifications.filter((item) => !item.read);
  const read = notifications.filter((item) => item.read);
  // [알림 비우기]: 지금 보이는 탭과 상관없이 내 알림 전부를 지운다 (7일보다 오래된 것 포함)
  const clearAll = () => { setTab("all"); onClear?.(); };

  const renderItem = (item: Notification) => {
    const body = <><span className="nitem__type" style={{ color: typeColor(item.title) }}>{item.title}</span><span className="nitem__msg">{item.message}</span><span className="nitem__time">{formatNotificationTime(item.createdAt)}</span></>;
    const className = `nitem ${item.read ? "nitem--read" : "nitem--unread"}`;
    return <li key={item.id}>{item.targetPath && onNavigate ? <button aria-label={`${item.title} ${item.message} ${formatNotificationTime(item.createdAt)}`} className={className} type="button" onClick={() => onNavigate(item.targetPath!)}>{body}</button> : <div className={className}>{body}</div>}</li>;
  };

  return <aside className="notification-panel npanel" aria-label="알림 패널">
    <div className="npanel__head"><h2>알림</h2><div className="npanel__actions">{state.status === "ready" && unread.length > 0 ? <button type="button" className="npanel__icon" aria-label="모두 읽음" title="모두 읽음" onClick={onMarkAllRead}><Icon name="check" size={20} strokeWidth={2.2} /></button> : null}{onClear && state.status === "ready" && recent.length > 0 ? <button type="button" className="npanel__icon" aria-label="알림 비우기" title="알림 비우기" onClick={clearAll}><Icon name="trash" size={18} /></button> : null}</div></div>
    {tabs.length > 1 ? <div className="npanel__tabs" role="tablist" aria-label="알림 종류">
      {[{ key: "all" as TabKey, label: "전체" }, ...tabs].map((item) => {
        const fresh = (item.key === "all" ? recent : recent.filter((notification) => tabOf(notification) === item.key)).filter((notification) => !notification.read).length;
        return <button key={item.key} type="button" role="tab" aria-selected={current === item.key} className={current === item.key ? "is-on" : undefined} onClick={() => setTab(item.key)}>
          {item.label}{fresh ? <span className="npanel__tab-count" aria-label={`새 알림 ${fresh}건`}>{fresh}</span> : null}
        </button>;
      })}
    </div> : null}
    {state.status === "ready"
      ? notifications.length === 0
        ? <div className="npanel__empty"><strong>알림이 없습니다.</strong><p>{department === "legal" ? "새 검토 요청이 접수되면 알려드립니다." : "심의 결과나 법무팀 의견이 도착하면 알려드립니다."}</p></div>
        : <>
          {unread.length > 0 ? <><div className="npanel__group">새 알림</div><ul className="npanel__list">{unread.map(renderItem)}</ul></> : null}
          {read.length > 0 ? <><div className="npanel__group">지난 알림</div><ul className="npanel__list">{read.map(renderItem)}</ul></> : null}
        </>
      : state.status === "empty" ? <div className="npanel__empty"><NotificationEmptyState message={state.message} /></div>
        // 12/24: 불러오는 중은 알림 한 줄(종류, 문장, 시각) 모양 그대로 반짝인다 (가운데 정렬 칸 안에서 상자가 세로 막대로 줄어들던 것)
        : state.status === "loading" ? <div className="npanel__loading" role="status">{[0, 1, 2, 3].map((row) => <div key={row} className="nitem npanel__skel" aria-hidden="true"><span className="skeleton npanel__skel-type" /><span className="skeleton npanel__skel-msg" /><span className="skeleton npanel__skel-time" /></div>)}<span className="sr-only">불러오는 중</span></div>
        : <div className="npanel__empty"><StateView state={state} /></div>}
  </aside>;
}
