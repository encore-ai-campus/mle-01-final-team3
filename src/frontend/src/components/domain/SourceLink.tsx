import type { MouseEvent, ReactNode } from "react";

export type OpenSource = (url: string, text?: string | null, page?: number | null) => Promise<{ blob: Blob; page: number | null }>;

/** 내려받기로만 열리는 원문 PDF 주소 (법령 별표 파일, 식약처 사례집 첨부). 이런 주소는 #page를 붙여도 쪽 이동이 안 된다 */
export const isPdfDownload = (url: string) =>
  /^https:\/\/(www\.)?law\.go\.kr\/LSW\/flDownload\.do\?/i.test(url) || /^https:\/\/(www\.)?mfds\.go\.kr\/brd\/[^/?]+\/down\.do\?/i.test(url);

/** 원문 링크. PDF 내려받기 주소면 서버가 받아 온 PDF를 새 탭의 브라우저 PDF 보기로 열고, 근거가 있는 쪽(#page=N)으로 넘긴다.
 *  서버가 실패하면 원래 주소로 연다 (지금처럼 내려받기). */
export function SourceLink({ url, text, page, openSource, children }: { url: string; text?: string | null; page?: number | null; openSource?: OpenSource; children: ReactNode }) {
  if (!openSource || !isPdfDownload(url)) return <a href={url} target="_blank" rel="noopener noreferrer">{children}</a>;
  const open = async (event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    // 팝업 차단을 피하려고 누른 순간 빈 탭을 먼저 연다
    const tab = window.open("", "_blank");
    if (tab?.document?.body) { tab.document.title = "원문 PDF"; tab.document.body.textContent = "원문 PDF를 불러오는 중입니다…"; }
    try {
      const result = await openSource(url, text, page);
      const blob = result.blob.type === "application/pdf" ? result.blob : new Blob([result.blob], { type: "application/pdf" });
      const blobUrl = URL.createObjectURL(blob);
      const target = result.page ? `${blobUrl}#page=${result.page}` : blobUrl;
      if (tab) tab.location.href = target; else window.open(target, "_blank");
      window.setTimeout(() => URL.revokeObjectURL(blobUrl), 10 * 60 * 1000);
    } catch {
      if (tab) tab.location.href = url; else window.open(url, "_blank", "noopener");
    }
  };
  return <a href={url} target="_blank" rel="noopener noreferrer" onClick={(event) => { void open(event); }}>{children}</a>;
}
