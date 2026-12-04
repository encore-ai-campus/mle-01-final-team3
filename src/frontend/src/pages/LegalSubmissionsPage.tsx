import { useParams } from "react-router-dom";
import type { DataProvider } from "../types/api";
import { LegalReviewInbox } from "./LegalReviewInbox";
import { LegalReviewDetail } from "./LegalReviewDetail";

export function LegalSubmissionsPage({ provider }: { provider: DataProvider }) {
  const { submissionId } = useParams();
  return submissionId ? <LegalReviewDetail provider={provider} submissionId={submissionId} /> : <LegalReviewInbox provider={provider} />;
}
