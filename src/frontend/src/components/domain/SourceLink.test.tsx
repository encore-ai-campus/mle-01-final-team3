import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { isPdfDownload, SourceLink } from "./SourceLink";

const LAW_PDF = "https://www.law.go.kr/LSW/flDownload.do?flSeq=164784231";

describe("SourceLink", () => {
  afterEach(() => { vi.restoreAllMocks(); });

  it("recognizes only PDF download addresses", () => {
    expect(isPdfDownload(LAW_PDF)).toBe(true);
    expect(isPdfDownload("https://www.mfds.go.kr/brd/m_218/down.do?brd_id=data0013&seq=33711")).toBe(true);
    expect(isPdfDownload("https://www.law.go.kr/법령/식품표시광고법/제8조")).toBe(false);
    expect(isPdfDownload("https://www.mfds.go.kr/brd/m_1060/view.do?seq=15187")).toBe(false);
  });

  it("opens the fetched PDF at the found page", async () => {
    const tab = { document: { title: "", body: { textContent: "" } }, location: { href: "" } };
    vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    URL.createObjectURL = vi.fn(() => "blob:pdf-1");
    URL.revokeObjectURL = vi.fn();
    const openSource = vi.fn().mockResolvedValue({ blob: new Blob(["%PDF"], { type: "application/pdf" }), page: 3 });
    render(<SourceLink url={LAW_PDF} text="감사장·체험기" openSource={openSource}>별표 1</SourceLink>);
    await userEvent.click(screen.getByRole("link", { name: "별표 1" }));
    expect(openSource).toHaveBeenCalledWith(LAW_PDF, "감사장·체험기", undefined);
    await waitFor(() => expect(tab.location.href).toBe("blob:pdf-1#page=3"));
  });

  it("falls back to the original address when the server fails", async () => {
    const tab = { document: { title: "", body: { textContent: "" } }, location: { href: "" } };
    vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    const openSource = vi.fn().mockRejectedValue(new Error("502"));
    render(<SourceLink url={LAW_PDF} openSource={openSource}>별표 1</SourceLink>);
    await userEvent.click(screen.getByRole("link", { name: "별표 1" }));
    await waitFor(() => expect(tab.location.href).toBe(LAW_PDF));
  });

  it("keeps a plain link for law article pages", () => {
    render(<SourceLink url="https://www.law.go.kr/법령/식품표시광고법/제8조" openSource={vi.fn()}>제8조</SourceLink>);
    expect(screen.getByRole("link", { name: "제8조" })).toHaveAttribute("target", "_blank");
  });
});
