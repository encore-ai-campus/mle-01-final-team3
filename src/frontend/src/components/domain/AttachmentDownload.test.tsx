import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AttachmentDownload } from "./AttachmentDownload";

describe("attachment download", () => {
  it("shows an API download failure without navigating away from the report", async () => {
    const download = vi.fn().mockRejectedValue(new Error("첨부 파일을 조회할 권한이 없습니다."));
    render(<AttachmentDownload name="근거.pdf" download={download} />);

    await userEvent.click(screen.getByRole("button", { name: "근거.pdf" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("첨부 파일을 조회할 권한이 없습니다.");
  });
});
