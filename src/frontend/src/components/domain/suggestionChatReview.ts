// 보고서 상세 → AI 추천 문구 창에 보여 줄 심의 정보
import type { ReviewDetail } from "../../types/domain";
import { categoryLabel } from "./reportFormat";
import { evidencePlace } from "./evidenceFormat";
import { withoutPageNo } from "../../api/runEvents";
import type { SuggestionChatReview } from "./SuggestionChatDialog";

export function toSuggestionChatReview(detail: ReviewDetail): SuggestionChatReview | null {
  const report = detail.backendReport;
  if (!report) return null;
  const findings = report.findings
    .filter((finding) => finding.decision === "UNSUITABLE")
    .map((finding) => {
      const source = finding.sources[0];
      // 12/29: 위치는 보고서 근거 카드와 같은 이름으로. 마케팅 화면이라 쪽, 사례 번호는 뺀다 ("별표 1 / 원본 줄 17-17" → "별표 1 제1호 나목")
      return { phrase: finding.text, reason: finding.rationale, basis: source ? [source.title, withoutPageNo(evidencePlace(source.reference, source.chunkId))].filter(Boolean).join(" ") : null };
    });
  return {
    title: detail.title,
    version: report.version,
    categoryLabel: categoryLabel[detail.category] ?? detail.category,
    healthFunctional: detail.category === "HEALTH_FUNCTIONAL_FOOD",
    reviewedText: report.reviewedText,
    findings,
    productInfo: detail.additionalProductInfo ?? {},
    mainIngredients: detail.mainIngredients ?? [],
  };
}
