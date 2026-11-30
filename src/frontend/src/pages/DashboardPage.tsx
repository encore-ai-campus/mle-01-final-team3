import { useCallback, useEffect, useState } from "react";
import type { DataProvider } from "../types/api";
import type { DashboardSummary, DataState } from "../types/domain";
import { PageHeader } from "../components/layout/PageHeader";
import { StateView } from "../components/ui/StateView";
import { SummaryCard } from "../components/domain/SummaryCard";
import { TaskList } from "../components/domain/TaskList";
import { RecentReportTable } from "../components/domain/RecentReportTable";

export function DashboardPage({ provider }: { provider: DataProvider }) {
  const [state, setState] = useState<DataState<DashboardSummary>>({ status: "loading" });
  const load = useCallback(() => { setState({ status: "loading" }); void provider.getDashboard().then(setState); }, [provider]);
  useEffect(() => { load(); }, [load]);

  return (
    <div className="page-stack">
      <PageHeader eyebrow="FOOD GUARD" title="대시보드" description="식품 광고 심의 후속조치 현황을 확인하세요." />
      {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : (
        <>
          <div className="summary-grid">
            {state.data.metrics.map((metric, index) => <SummaryCard key={metric.id} label={metric.label} value={metric.value} tone={index === 0 ? "warning" : index === 1 ? "info" : "success"} />)}
          </div>
          <div className="dashboard-grid">
            <TaskList tasks={state.data.tasks} />
            <RecentReportTable reports={state.data.recentReports} />
          </div>
        </>
      )}
    </div>
  );
}
