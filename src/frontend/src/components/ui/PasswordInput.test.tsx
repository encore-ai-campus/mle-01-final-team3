import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TextField } from "./TextField";

describe("PasswordInput", () => {
  it("눈 아이콘을 누르고 있는 동안만 비밀번호가 보인다", () => {
    render(<TextField label="비밀번호" type="password" defaultValue="secret12" />);
    const input = screen.getByLabelText("비밀번호");
    const eye = screen.getByRole("button", { name: "비밀번호 보기" });
    expect(input).toHaveAttribute("type", "password");

    fireEvent.pointerDown(eye);
    expect(input).toHaveAttribute("type", "text");
    fireEvent.pointerUp(eye);
    expect(input).toHaveAttribute("type", "password");

    fireEvent.pointerDown(eye);
    fireEvent.pointerLeave(eye);
    expect(input).toHaveAttribute("type", "password");
  });

  it("키보드는 스페이스를 누르고 있는 동안만 보인다", () => {
    render(<TextField label="비밀번호" type="password" defaultValue="secret12" />);
    const input = screen.getByLabelText("비밀번호");
    const eye = screen.getByRole("button", { name: "비밀번호 보기" });
    fireEvent.keyDown(eye, { key: " " });
    expect(input).toHaveAttribute("type", "text");
    fireEvent.keyUp(eye, { key: " " });
    expect(input).toHaveAttribute("type", "password");
  });
});
