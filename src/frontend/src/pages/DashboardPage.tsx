import { useCallback, useEffect, useState } from "react";
import type { DataProvider } from "../types/api";
import type { DashboardSummary, DataState } from "../types/domain";
import { PageHeader } from "../components/layout/PageHeader";
import { StateView } from "../components/ui/StateView";
import { SummaryCard } from "../components/domain/SummaryCard";
import { TaskList } from "../components/domain/TaskList";
import { RecentReportTable } from "../components/domain/RecentReportTable";
import { Card } from "../components/ui/Card";

export function DashboardPage({ provider }: { provider: DataProvider }) {
  const [state, setState] = useState<DataState<DashboardSummary>>({ status: "loading" });
  const load = useCallback(() => { setState({ status: "loading" }); void provider.getDashboard().then(setState); }, [provider]);
  useEffect(() => { load(); }, [load]);

  return (
    <div className="page-stack">
      <PageHeader eyebrow="FOOD GUARD" title="대시보드" description="식품 광고 심의 후속조치 현황을 확인하세요." />
      {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : null}
      <div className="summary-grid">
        {state.status === "ready"
          ? state.data.metrics.map((metric, index) => <SummaryCard key={metric.id} label={metric.label} value={metric.value} tone={index === 0 ? "warning" : index === 1 ? "info" : "success"} />)
          : ["이번 달 현황", "처리 현황", "완료 현황"].map((label) => <SummaryCard key={label} label={label} value="—" />)}
      </div>
      <div className="dashboard-grid">
        {state.status === "ready" ? <TaskList tasks={state.data.tasks} /> : <Card><h2>할 일</h2><p>조회 후 표시됩니다.</p></Card>}
        {state.status === "ready" ? <RecentReportTable reports={state.data.recentReports} /> : <Card><h2>최근 접수 내역</h2><p>조회 후 표시됩니다.</p></Card>}
      </div>
    </div>
  );
}
