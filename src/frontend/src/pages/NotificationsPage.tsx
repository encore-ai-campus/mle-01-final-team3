import { useCallback, useEffect, useState } from "react";
import type { DataProvider } from "../types/api";
import type { DataState, NotificationFeed } from "../types/domain";
import { PageHeader } from "../components/layout/PageHeader";
import { NotificationPanel } from "../components/domain/NotificationPanel";
import { markAllReadOptimistically } from "../utils/notificationReadAll";

export function NotificationsPage({ provider, clearKey }: { provider: DataProvider; clearKey?: string }) {
  const [state, setState] = useState<DataState<NotificationFeed>>({ status: "loading" });
  const load = useCallback(() => { setState({ status: "loading" }); void provider.listNotifications().then(setState); }, [provider]);
  useEffect(() => { load(); }, [load]);
  const markAllRead = () => markAllReadOptimistically(provider, state, setState);
  return <div className="page-stack"><PageHeader eyebrow="ACTIVITY" title="알림" description="새로운 작업과 처리 결과를 확인하세요." /><NotificationPanel state={state} onMarkAllRead={markAllRead} onClose={() => undefined} clearKey={clearKey} /></div>;
}
