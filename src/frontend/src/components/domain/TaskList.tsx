import { Link, useLocation } from "react-router-dom";
import type { DashboardTask } from "../../types/domain";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";
import { withRouteContext } from "../../utils/routeContext";

export function TaskList({ tasks }: { tasks: DashboardTask[] }) {
  const { search } = useLocation();
  const overviewPath = tasks[0]?.path.startsWith("/legal-submissions") ? "/legal-submissions" : "/reviews";
  return <Card><div className="section-heading"><div><h2>할 일</h2><p>처리가 필요한 검토 업무입니다.</p></div><Link to={withRouteContext(overviewPath, search)}>전체 보기</Link></div>{tasks.length === 0 ? <p>처리할 일이 없습니다.</p> : <ul className="task-list">{tasks.map((task) => <li key={task.id}><div><strong>{task.label}</strong><small aria-hidden="true">{task.count}건</small></div><Badge tone={task.count > 0 ? "warning" : "neutral"}>{`${task.count}건`}</Badge><Link aria-label={`${task.label} 열기`} to={withRouteContext(task.path, search)}>열기</Link></li>)}</ul>}</Card>;
}
