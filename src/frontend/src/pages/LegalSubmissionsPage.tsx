import { useParams } from "react-router-dom";
import type { DataProvider } from "../types/api";
import { ReviewInbox } from "./ReviewInbox";
import { LegalReviewDetail } from "./LegalReviewDetail";

export function LegalSubmissionsPage({ provider }: { provider: DataProvider }) {
  const { submissionId } = useParams();
  return submissionId ? <LegalReviewDetail provider={provider} submissionId={submissionId} /> : <ReviewInbox provider={provider} mode="legal" />;
}
