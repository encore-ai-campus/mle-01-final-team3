import type { DataProvider } from "../types/api";
import { ReviewInbox } from "./ReviewInbox";

export function ReviewsPage({ provider }: { provider: DataProvider }) {
  return <ReviewInbox provider={provider} mode="marketing" />;
}
