import { Link, useLocation } from "react-router-dom";
import type { DashboardRecentReport } from "../../types/domain";
import { DataTable } from "../ui/DataTable";
import { Card } from "../ui/Card";
import { ReviewStatusBadge } from "./ReviewStatusBadge";
import { withRouteContext } from "../../utils/routeContext";

const categoryLabel: Record<string, string> = { GENERAL_FOOD: "일반식품", HEALTH_FUNCTIONAL_FOOD: "건강기능식품", CHILDREN_PREFERRED_FOOD: "어린이기호식품" };

function JudgmentPill({ judgment }: { judgment: DashboardRecentReport["judgment"] }) {
  const [label, tone] = judgment === "approved" ? ["적합", "success"] : judgment === "rejected" ? ["부적합", "danger"] : ["판정 보류", "muted"];
  return <span className={`dashboard-pill dashboard-pill--dot dashboard-pill--${tone}`}>{label}</span>;
}

function StagePill({ row }: { row: DashboardRecentReport }) {
  if (row.legalStatus && row.legalStatus !== "NOT_SENT") return <span className="dashboard-pill dashboard-pill--legal">법무 검토</span>;
  if (!row.version) return <span className="dashboard-pill dashboard-pill--muted">심의 중</span>;
  return <span className={row.version === 1 ? "dashboard-pill dashboard-pill--first" : "dashboard-pill dashboard-pill--recheck"}>{row.version}차 심의</span>;
}

function LegalProgress({ row }: { row: DashboardRecentReport }) {
  if (row.legalStatus === "OPINION_SENT") return <span className="dashboard-pill dashboard-pill--dot dashboard-pill--warning">의견 도착</span>;
  if (row.legalStatus === "IN_REVIEW") return <span className="dashboard-pill dashboard-pill--dot dashboard-pill--info">검토 중</span>;
  if (row.legalStatus === "PENDING") return <span className="dashboard-pill dashboard-pill--dot dashboard-pill--muted">검토 대기</span>;
  if (row.judgment === "approved") return <span className="dashboard-pill dashboard-pill--dot dashboard-pill--muted">요청 전</span>;
  return <span className="dashboard-muted">–</span>;
}

/** 법무 처리 상태: 검토 대기 · 검토 중 · 검토 의견 전송 (시안 LGD) */
function LegalStatusPill({ status }: { status: DashboardRecentReport["status"] }) {
  if (status === "legal-in-progress") return <span className="dashboard-pill dashboard-pill--dot dashboard-pill--info">검토 중</span>;
  if (status === "legal-pending") return <span className="dashboard-pill dashboard-pill--dot dashboard-pill--muted">검토 대기</span>;
  if (String(status).startsWith("legal-")) return <span className="dashboard-pill dashboard-pill--dot dashboard-pill--success">검토 의견 전송</span>;
  return <ReviewStatusBadge status={status} />;
}

export function RecentReportTable({ reports }: { reports: DashboardRecentReport[] }) {
  const { search } = useLocation();
  const legal = reports[0]?.detailPath.startsWith("/legal-submissions") ?? false;
  const marketing = reports.some((row) => row.category);
  const action = { key: "action", header: "", render: (row: DashboardRecentReport) => <Link className="button button--secondary dashboard-open" to={withRouteContext(row.detailPath, search)}>결과 보기</Link> };
  const columns = marketing
    ? [
      { key: "title", header: "제품명", render: (row: DashboardRecentReport) => <Link className="dashboard-title-link" to={withRouteContext(row.detailPath, search)}>{row.title}</Link> },
      { key: "category", header: "분류", render: (row: DashboardRecentReport) => <span className="dashboard-muted">{categoryLabel[row.category ?? ""] ?? row.category ?? "—"}</span> },
      { key: "stage", header: "검토 단계", render: (row: DashboardRecentReport) => <StagePill row={row} /> },
      { key: "judgment", header: "AI 판정", render: (row: DashboardRecentReport) => <JudgmentPill judgment={row.judgment} /> },
      { key: "legal", header: "법무 진행", render: (row: DashboardRecentReport) => <LegalProgress row={row} /> },
      action,
    ]
    : [
      { key: "title", header: "보고서명", render: (row: DashboardRecentReport) => <Link className="dashboard-title-link" to={withRouteContext(row.detailPath, search)}>{row.title}</Link> },
      { key: "judgment", header: "AI 판정", render: (row: DashboardRecentReport) => <JudgmentPill judgment={row.judgment} /> },
      { key: "status", header: "처리 상태", render: (row: DashboardRecentReport) => <LegalStatusPill status={row.status} /> },
      { key: "author", header: "담당자", render: (row: DashboardRecentReport) => row.author === "미지정" ? "—" : row.author },
      { key: "submitted", header: "접수일", render: (row: DashboardRecentReport) => <span className="inbox-date">{row.submittedAt ? row.submittedAt.slice(0, 10).replaceAll("-", ".") : "—"}</span> },
      action,
    ];
  return <Card className="dashboard-recent"><div className="section-heading"><h2>{legal ? "최근 접수 보고서" : "최근 검토 결과"}</h2><Link className="dashboard-more" to={withRouteContext(legal ? "/legal-submissions" : "/reviews", search)}>전체 보기</Link></div>{reports.length === 0 ? <div className="report-empty">{legal
    ? <><strong>접수된 보고서가 없습니다.</strong><p>마케팅팀이 보고서를 전송하면 이곳에 표시됩니다.</p></>
    : <><strong>아직 보고서가 없습니다.</strong><p>심의 요청한 보고서가 이곳에 표시됩니다.</p></>}</div> : <DataTable rows={reports.slice(0, 10)} getRowKey={(row) => row.id} emptyState="" columns={columns} />}</Card>;
}
