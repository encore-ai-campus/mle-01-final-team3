/** yyyy-mm-dd (내 컴퓨터 날짜 기준) */
const localDay = (time: number) => { const d = new Date(time); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

/** 의견 전송일이 고른 기간 안인지. 기간을 안 골랐으면 모두 통과, 골랐는데 아직 안 보낸 건은 빠진다 */
export function decidedInRange(decidedAt: string | null, period: string, from: string, to: string, now = Date.now()): boolean {
  if (!period) return true;
  if (!decidedAt) return false;
  const day = decidedAt.slice(0, 10);
  const today = localDay(now);
  if (period === "TODAY") return day === today;
  if (period === "LAST_7_DAYS") return day >= localDay(now - 6 * 86400000) && day <= today;
  if (period === "LAST_30_DAYS") return day >= localDay(now - 29 * 86400000) && day <= today;
  if (period === "RANGE") return (!from || day >= from) && (!to || day <= to);
  return true;
}
