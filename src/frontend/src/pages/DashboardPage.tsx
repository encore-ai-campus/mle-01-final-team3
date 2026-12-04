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
      <PageHeader eyebrow="FOOD GUARD" title="대시보드" description="접수된 보고서 현황과 할 일을 확인합니다." />
      {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : null}
      <div className="summary-grid">
        {state.status === "ready"
          ? state.data.metrics.map((metric) => <SummaryCard key={metric.id} label={metric.label} value={metric.value} tone={typeof metric.value === "number" && metric.value > 0 ? "success" : "neutral"} />)
          : ["이번 달 접수", "검토 적합", "검토 부적합"].map((label) => <SummaryCard key={label} label={label} value="—" />)}
      </div>
      {state.status === "ready" && state.data.role === "LEGAL" ? <p className="field__hint">검토 적합·부적합 집계는 백엔드 판정 API 연결 후 표시됩니다.</p> : null}
      <div className="dashboard-grid">
        {state.status === "ready" ? <TaskList tasks={state.data.tasks} /> : <Card><h2>할 일</h2><p>조회 후 표시됩니다.</p></Card>}
        {state.status === "ready" ? <RecentReportTable reports={state.data.recentReports} /> : <Card><h2>최근 접수 내역</h2><p>조회 후 표시됩니다.</p></Card>}
      </div>
    </div>
  );
}
