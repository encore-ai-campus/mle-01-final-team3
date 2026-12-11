// 보고서 화면(마케팅·법무)이 함께 쓰는 표기
export const categoryLabel: Record<string, string> = {
  GENERAL_FOOD: "일반식품",
  HEALTH_FUNCTIONAL_FOOD: "건강기능식품",
  CHILDREN_PREFERRED_FOOD: "어린이기호식품",
};

export const legalStatusLabel = { PENDING: "검토 대기", IN_REVIEW: "검토 중", OPINION_SENT: "의견 도착" } as const;
export const decisionLabel = (decision?: string | null) => decision === "SUITABLE" ? "적합" : decision === "UNSUITABLE" ? "부적합" : "";
/** 2026-12-11T… → 2026.12.11 (시안 날짜 형식) */
export const dotDate = (value?: string | null) => value ? value.slice(0, 10).replace(/-/g, ".") : "";
