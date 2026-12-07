import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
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
      <PageHeader title="대시보드" description={state.status === "ready" && state.data.role === "LEGAL" ? "오늘 접수된 보고서와 처리할 일을 확인합니다." : "광고 문구 심의 현황과 처리할 일을 확인합니다."} actions={state.status === "ready" && state.data.role === "MARKETING" ? <Link className="button" to="/checks/new">+ 새 검토</Link> : null} />
      {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : null}
      <div className="summary-grid">
        {state.status === "ready"
          ? state.data.metrics.map((metric) => <SummaryCard key={metric.id} label={metric.label} value={metric.value} tone={typeof metric.value === "number" && metric.value > 0 ? "success" : "neutral"} />)
          : ["이번 달 접수", "이번 달 의견 전송"].map((label) => <SummaryCard key={label} label={label} value="—" />)}
      </div>
      <div className="dashboard-grid">
        {state.status === "ready" ? <TaskList tasks={state.data.tasks} /> : <Card><h2>할 일</h2><p>조회 후 표시됩니다.</p></Card>}
        {state.status === "ready" ? <RecentReportTable reports={state.data.recentReports} /> : <Card><h2>최근 접수 내역</h2><p>조회 후 표시됩니다.</p></Card>}
      </div>
    </div>
  );
}
