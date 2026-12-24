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
/** 2026-12-11T19:42…+09:00 → 2026.12.11 19:42 (보고서 화면용, 12/24). 백엔드가 한국 시각으로 보낸다 */
export const dotDateTime = (value?: string | null) => value ? `${dotDate(value)}${value.length >= 16 ? ` ${value.slice(11, 16)}` : ""}` : "";
/** PDF 파일 이름 (12/23): 제품명_AI심의보고서_v2_20261223.pdf · 법무는 제품명_법무검토보고서_… . 날짜는 내려받은 날.
 *  파일 이름에 못 쓰는 글자는 _로 바꾼다. 백엔드 pdf.py의 report_filename과 같은 형식 */
export function reportFilename(title: string, version: number | null | undefined, legal = false, today = new Date()): string {
  const name = title.replace(/[\\/:*?"<>|]/g, "_").replace(/\s+/g, " ").trim() || "보고서";
  const day = `${today.getFullYear()}${String(today.getMonth() + 1).padStart(2, "0")}${String(today.getDate()).padStart(2, "0")}`;
  return `${name}_${legal ? "법무검토보고서" : "AI심의보고서"}${version ? `_v${version}` : ""}_${day}.pdf`;
}
