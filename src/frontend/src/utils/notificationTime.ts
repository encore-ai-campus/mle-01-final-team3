// 시안 표기: 방금 · N분 전 · N시간 전 · 어제 HH:MM · yyyy.mm.dd
export function formatNotificationTime(value: string, now = Date.now()): string {
  const time = Date.parse(value);
  if (Number.isNaN(time)) return value;
  const diff = now - time;
  const minutes = Math.floor(diff / 60000);
  if (diff >= 0 && minutes < 1) return "방금";
  if (diff >= 0 && minutes < 60) return `${minutes}분 전`;
  const date = new Date(time);
  const today = new Date(now);
  const sameDay = (a: Date, b: Date) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  if (diff >= 0 && sameDay(date, today)) return `${Math.floor(minutes / 60)}시간 전`;
  const yesterday = new Date(now - 24 * 60 * 60 * 1000);
  const hhmm = `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
  if (sameDay(date, yesterday)) return `어제 ${hhmm}`;
  return `${date.getFullYear()}.${String(date.getMonth() + 1).padStart(2, "0")}.${String(date.getDate()).padStart(2, "0")}`;
}
