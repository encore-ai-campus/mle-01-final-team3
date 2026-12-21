import { useLocation, useParams } from "react-router-dom";
import type { DataProvider } from "../types/api";
import { ReviewInbox } from "./ReviewInbox";
import { LegalReviewDetail } from "./LegalReviewDetail";
import { PreviousReportPage } from "./PreviousReportPage";
import { readVersion, withoutVersion } from "../utils/reportVersion";

export function LegalSubmissionsPage({ provider }: { provider: DataProvider }) {
  const { submissionId } = useParams();
  const { search } = useLocation();
  const version = readVersion(search);
  if (submissionId && version && provider.reviewFlow) return <PreviousReportPage reviewFlow={provider.reviewFlow} submissionId={submissionId} version={version} inboxPath="/legal-submissions" latestPath={`/legal-submissions/${encodeURIComponent(submissionId)}${withoutVersion(search)}`} />;
  return submissionId ? <LegalReviewDetail provider={provider} submissionId={submissionId} /> : <ReviewInbox provider={provider} mode="legal" />;
}
