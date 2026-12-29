import { describe, expect, it } from "vitest";
import type { ReviewDetail } from "../../types/domain";
import { toSuggestionChatReview } from "./suggestionChatReview";

const detail = (source: { reference: string; chunkId: string | null }) => ({
  title: "하루 한 병 건강음료", category: "GENERAL_FOOD", additionalProductInfo: {}, mainIngredients: [],
  backendReport: { version: 1, reviewedText: "광고", findings: [{ decision: "UNSUITABLE", text: "당뇨 걱정 끝", rationale: "질병 치료",
    sources: [{ title: "식품 등의 표시ㆍ광고에 관한 법률 시행령", url: null, lawText: null, noticeNo: null, effectiveDate: null, ...source }] }] },
}) as unknown as ReviewDetail;

describe("AI 추천 창의 법령 근거", () => {
  it("shows the annex row as 호·목 instead of raw line numbers", () => {
    const review = toSuggestionChatReview(detail({ reference: "별표 1 / 원본 줄 84-85", chunkId: "426e03491e10c123:B001:R030" }));
    expect(review?.findings[0].basis).toBe("식품 등의 표시ㆍ광고에 관한 법률 시행령 별표 1 제5호 사목");
  });
  it("drops raw line numbers when the row is not known", () => {
    const review = toSuggestionChatReview(detail({ reference: "별표 1 / 원본 줄 17-17", chunkId: null }));
    expect(review?.findings[0].basis).toBe("식품 등의 표시ㆍ광고에 관한 법률 시행령 별표 1");
  });
  it("drops page numbers on this marketing screen", () => {
    const review = toSuggestionChatReview(detail({ reference: "page 12", chunkId: "kfs:PG012" }));
    expect(review?.findings[0].basis).toBe("식품 등의 표시ㆍ광고에 관한 법률 시행령");
  });
});
