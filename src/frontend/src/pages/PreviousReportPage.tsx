import { reportFilename } from "../components/domain/reportFormat";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { toApiError } from "../api/errors";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import type { ReportVersions } from "../api/reviewFlowTypes";
import { PdfAction } from "../components/domain/PdfAction";
import { VersionReport } from "../components/domain/VersionReport";
import { PageHeader } from "../components/layout/PageHeader";
import { StateView } from "../components/ui/StateView";
import type { DataState } from "../types/domain";

/** 이전 버전 보고서 (시안 VH-10·18). 확인만 할 수 있다. 법무가 열어도 검토가 시작되지 않는다 */
export function PreviousReportPage({ reviewFlow, version, reviewId, submissionId, inboxPath, latestPath }: { reviewFlow: ReviewFlowApi; version: number; inboxPath: string; latestPath: string } & ({ reviewId: string; submissionId?: undefined } | { submissionId: string; reviewId?: undefined })) {
  const navigate = useNavigate();
  const legalView = submissionId !== undefined;
  const [state, setState] = useState<DataState<ReportVersions>>({ status: "loading" });
  const load = useCallback(() => {
    let active = true;
    setState({ status: "loading" });
    (submissionId !== undefined ? reviewFlow.getSubmissionVersions(submissionId) : reviewFlow.getReviewVersions(reviewId))
      .then((data) => { if (active) setState({ status: "ready", data }); }, (cause) => { if (active) setState({ status: "error", error: toApiError(cause) }); });
    return () => { active = false; };
  }, [reviewFlow, reviewId, submissionId]);
  useEffect(() => load(), [load]);

  const versions = state.status === "ready" ? state.data : null;
  const report = versions?.items.find((item) => item.version === version);
  const latest = versions?.items[0]?.version;
  return <div className={legalView ? "page-stack ai-report-page legal-report-page" : "page-stack ai-report-page"}>
    <PageHeader back={{ label: "검토함으로", href: inboxPath, onClick: () => navigate(inboxPath) }} title={legalView ? "검토 보고서" : "AI 심의 보고서"}
      description={legalView ? "마케팅팀이 검토를 요청한 보고서와 AI 판단 근거를 확인하고 검토 의견을 보냅니다." : "광고 문구의 판단 결과와 근거를 확인합니다."}
      actions={versions && report ? <PdfAction pdfUrl={null} download={() => reviewFlow.downloadReport(versions.reviewId, submissionId, version)} filename={reportFilename(versions.title, version, legalView)} /> : null} />
    {state.status !== "ready" ? <StateView state={state} onRetry={load} /> : <>
      <div className="old-version-note"><span>{!report ? <b>해당 버전의 보고서를 찾을 수 없습니다.</b> : version === latest ? <b>최신 버전(v{version}) 보고서입니다.</b> : <><b>이전 버전(v{version}) 보고서입니다.</b> 확인만 할 수 있습니다.</>}</span><Link className="button button--secondary" to={latestPath}>최신 버전{latest ? `(v${latest})` : ""} 보기</Link></div>
      {report ? <VersionReport version={report} meta={{ title: state.data.title, category: state.data.productCategory, author: state.data.author?.name ?? "미지정" }} reviewFlow={reviewFlow} legalView={legalView} label="이전 버전 보고서" /> : null}
    </>}
  </div>;
}
