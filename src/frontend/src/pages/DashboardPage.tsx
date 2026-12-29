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
import { CountUp } from "../components/ui/CountUp";
import { Icon, type IconName } from "../components/ui/Icon";
import { Button } from "../components/ui/Button";
import { ServiceGuideDialog } from "../components/domain/ServiceGuideDialog";


/** 위쪽 숫자 카드 아이콘 (12/24) */
const METRIC_ICON: Record<string, IconName> = {
  "completed-reviews": "file", "ra-reviews": "pencil", "legal-sent-reviews": "send",
  "received-this-month": "inbox", "opinion-sent-this-month": "send",
};

export function DashboardPage({ provider }: { provider: DataProvider }) {
  const [state, setState] = useState<DataState<DashboardSummary>>({ status: "loading" });
  const load = useCallback(() => { setState({ status: "loading" }); void provider.getDashboard().then(setState); }, [provider]);
  useEffect(() => { load(); }, [load]);
  const [guideOpen, setGuideOpen] = useState(false);
  const role = state.status === "ready" ? state.data.role : null;
  // 서비스 안내서는 마케팅·법무만 (시안 MB-40, LB-49)
  const guideRole = role === "MARKETING" || role === "LEGAL" ? role : null;

  return (
    <div className="page-stack dashboard-page">
      <PageHeader title="업무 현황" description={state.status === "ready" && state.data.role === "LEGAL" ? "오늘 접수된 보고서와 처리할 일을 확인합니다." : "광고 문구 검토 현황과 최근 결과를 확인합니다."} actions={guideRole ? <><Button variant="secondary" onClick={() => setGuideOpen(true)}><Icon name="book" size={16} />서비스 안내서</Button>{guideRole === "MARKETING" ? <Link className="button" to="/checks/new">+ 새 검토</Link> : null}</> : null} />
      {guideRole ? <ServiceGuideDialog role={guideRole} open={guideOpen} onClose={() => setGuideOpen(false)} /> : null}
      {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : null}
      <div className="summary-grid">
        {state.status === "ready"
          ? state.data.metrics.map((metric, index) => <Card key={metric.id} className={`dashboard-stat dashboard-stat--${["dark", "purple", "green"][index % 3]}`}>
            <span className="dashboard-stat__icon"><Icon name={METRIC_ICON[metric.id] ?? "file"} size={22} /></span>
            <div className="dashboard-stat__body"><span className="dashboard-stat__label">{metric.label}</span><p className="dashboard-stat__value"><strong>{typeof metric.value === "number" ? <CountUp value={metric.value} /> : metric.value}</strong>{typeof metric.value === "number" ? <span>건</span> : null}</p></div>
          </Card>)
          : ["이번 달 접수", "이번 달 의견 전송"].map((label) => <SummaryCard key={label} label={label} value="—" />)}
      </div>
      <div className="dashboard-grid">
        {state.status === "ready" ? <TaskList tasks={state.data.tasks} /> : <Card><h2>할 일</h2><p>조회 후 표시됩니다.</p></Card>}
        {state.status === "ready" ? <RecentReportTable reports={state.data.recentReports} /> : <Card><h2>최근 접수 내역</h2><p>조회 후 표시됩니다.</p></Card>}
      </div>
    </div>
  );
}
