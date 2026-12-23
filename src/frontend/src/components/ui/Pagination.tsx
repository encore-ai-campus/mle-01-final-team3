import { Icon } from "./Icon";

/** 보여 줄 쪽 번호: 처음·끝은 늘, 지금 쪽 앞뒤 1쪽씩. 사이가 비면 "…" (예: 1 … 4 5 6 … 11) */
export function pageItems(current: number, count: number): (number | "gap")[] {
  const keep = new Set([1, count, current - 1, current, current + 1].filter((n) => n >= 1 && n <= count));
  // 끝 쪽 근처에서는 번호가 너무 적어지지 않게 한 칸 더 채운다
  if (current <= 3) [2, 3, 4].forEach((n) => n <= count && keep.add(n));
  if (current >= count - 2) [count - 1, count - 2, count - 3].forEach((n) => n >= 1 && keep.add(n));
  const pages = [...keep].sort((a, b) => a - b);
  const items: (number | "gap")[] = [];
  pages.forEach((n, index) => {
    if (index > 0 && n - pages[index - 1] > 1) items.push(n - pages[index - 1] === 2 ? n - 1 : "gap");
    items.push(n);
  });
  return items;
}

/** 목록 아래 쪽 번호: ‹ 1 2 3 … 11 › */
export function Pagination({ current, count, onChange }: { current: number; count: number; onChange: (page: number) => void }) {
  if (count <= 1) return null;
  return <nav className="pagination" aria-label="페이지">
    <button type="button" className="pagination__arrow" aria-label="이전 페이지" disabled={current === 1} onClick={() => onChange(current - 1)}><Icon name="chevronLeft" size={16} /></button>
    {pageItems(current, count).map((item, index) => item === "gap"
      ? <span key={`gap-${index}`} className="pagination__gap" aria-hidden="true">…</span>
      : <button key={item} type="button" className={item === current ? "is-on" : undefined} aria-label={`${item}페이지`} aria-current={item === current ? "page" : undefined} onClick={() => onChange(item)}>{item}</button>)}
    <button type="button" className="pagination__arrow" aria-label="다음 페이지" disabled={current === count} onClick={() => onChange(current + 1)}><Icon name="chevronRight" size={16} /></button>
  </nav>;
}
