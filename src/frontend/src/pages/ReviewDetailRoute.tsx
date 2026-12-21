import { useLocation, useParams } from "react-router-dom";
import type { DataProvider } from "../types/api";
import type { ReviewWorkflowRole } from "../types/domain";
import { readVersion, withoutVersion } from "../utils/reportVersion";
import { PreviousReportPage } from "./PreviousReportPage";
import { ReviewDetailPage } from "./ReviewDetailPage";

/** /reviews/:reviewId 는 최신 보고서, ?version=1 이면 그 버전을 읽기 전용으로 */
export function ReviewDetailRoute({ provider, workflowRole }: { provider: DataProvider; workflowRole?: ReviewWorkflowRole }) {
  const { reviewId = "" } = useParams();
  const { search } = useLocation();
  const version = readVersion(search);
  if (version && provider.reviewFlow) return <PreviousReportPage reviewFlow={provider.reviewFlow} reviewId={reviewId} version={version} inboxPath={`/reviews${withoutVersion(search)}`} latestPath={`/reviews/${encodeURIComponent(reviewId)}${withoutVersion(search)}`} />;
  return <ReviewDetailPage provider={provider} workflowRole={workflowRole} />;
}
