import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { PdfAction } from "./PdfAction";

describe("PDF action", () => {
  it("shows a backend download error in the page", async () => {
    const download = vi.fn().mockRejectedValue(new Error("PDF 조회 권한이 없습니다."));
    render(<PdfAction pdfUrl={null} download={download} />);

    await userEvent.click(screen.getByRole("button", { name: "PDF 저장" }));

    expect(download).toHaveBeenCalledOnce();
    expect(await screen.findByRole("alert")).toHaveTextContent("PDF 조회 권한이 없습니다.");
  });
});
