import { Link, useLocation } from "react-router-dom";
import type { DashboardTask } from "../../types/domain";
import { Card } from "../ui/Card";
import { withRouteContext } from "../../utils/routeContext";

export function TaskList({ tasks }: { tasks: DashboardTask[] }) {
  const { search } = useLocation();
  const overviewPath = tasks[0]?.path.startsWith("/legal-submissions") ? "/legal-submissions" : "/reviews";
  return <Card><div className="section-heading"><h2>할 일 바로가기</h2><Link to={withRouteContext(overviewPath, search)}>전체 보기</Link></div>{tasks.length === 0 ? <p>처리할 일이 없습니다.</p> : <ul className="dashboard-task-grid">{tasks.map((task) => <li key={task.id}><Link aria-label={`${task.label} 열기`} to={withRouteContext(task.path, search)} className={task.count > 0 ? "dashboard-task-card dashboard-task-card--active" : "dashboard-task-card"}><span>{task.label}</span><strong>{task.count}건</strong><small>{task.count > 0 ? "보고서 보기 →" : "현재 해당 보고서가 없습니다."}</small></Link></li>)}</ul>}</Card>;
}
