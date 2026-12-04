import { Link, useLocation } from "react-router-dom";
import type { DashboardRecentReport } from "../../types/domain";
import { DataTable } from "../ui/DataTable";
import { Card } from "../ui/Card";
import { ReviewStatusBadge } from "./ReviewStatusBadge";
import { withRouteContext } from "../../utils/routeContext";

export function RecentReportTable({ reports }: { reports: DashboardRecentReport[] }) {
  const { search } = useLocation();
  return <Card><div className="section-heading"><h2>최근 접수 보고서</h2><Link to={withRouteContext(reports[0]?.detailPath.startsWith("/legal-submissions") ? "/legal-submissions" : "/reviews", search)}>검토함 전체 보기</Link></div>{reports.length === 0 ? <div className="report-empty"><strong>접수된 보고서가 없습니다.</strong><p>마케팅팀이 보고서를 전송하면 이곳에 표시됩니다.</p></div> : <DataTable rows={reports.slice(0, 10)} getRowKey={(row) => row.id} emptyState="" columns={[{ key: "title", header: "보고서명", render: (row) => <Link to={withRouteContext(row.detailPath, search)}>{row.title}</Link> }, { key: "judgment", header: "AI 판정", render: (row) => row.judgment === "approved" ? "적합" : row.judgment === "rejected" ? "부적합" : "판정 보류" }, { key: "status", header: "처리 상태", render: (row) => <ReviewStatusBadge status={row.status} /> }, { key: "author", header: "담당자", render: (row) => row.author === "미지정" ? "—" : row.author }, { key: "submitted", header: "접수일", render: (row) => row.submittedAt?.slice(0, 10) ?? "—" }, { key: "action", header: "", render: (row) => <Link className="button button--secondary" to={withRouteContext(row.detailPath, search)}>결과 보기</Link> }]} />}</Card>;
}
