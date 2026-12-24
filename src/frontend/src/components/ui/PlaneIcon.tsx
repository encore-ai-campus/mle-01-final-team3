/** 법무 요청 비행기 아이콘. filled: 의견 도착(꽉 찬), 아니면 검토 중(빈) — 검토함과 보고서 제목 옆에서 함께 쓴다 */
export function PlaneIcon({ filled = false, size = 16 }: { filled?: boolean; size?: number }) {
  return <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M22 2 15 22l-4-9-9-4 20-7z" fill={filled ? "currentColor" : "none"} /><path d="M22 2 11 13" stroke={filled ? "#fff" : "currentColor"} /></svg>;
}
