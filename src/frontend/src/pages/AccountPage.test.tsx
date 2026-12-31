import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { FixtureProvider } from "../api/fixtureProvider";
import { AccountPage } from "./AccountPage";

describe("AccountPage", () => {
  it("loads the account and keeps failed password input visible", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><AccountPage provider={new FixtureProvider("LG-38")} /></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "마이페이지" })).toBeInTheDocument();
    await user.type(screen.getByLabelText("새 비밀번호"), "password");
    await user.type(screen.getByLabelText("새 비밀번호 확인"), "different");
    await user.click(screen.getByRole("button", { name: "저장" }));
    expect(await screen.findByText("새 비밀번호가 일치하지 않습니다.")).toBeInTheDocument(); // 12/24: 서버에 보내기 전에 화면에서 막는다
    expect(screen.getByLabelText("새 비밀번호")).toHaveValue("password");
  });

  it("현재 비밀번호가 틀리면 그 칸 바로 아래에 오류가 뜨고, 다시 입력하면 사라진다", async () => {
    const user = userEvent.setup();
    const provider = new FixtureProvider("LG-38");
    vi.spyOn(provider, "updatePassword").mockResolvedValue({ status: "error", error: { kind: "http", message: "현재 비밀번호가 올바르지 않습니다.", code: "INVALID_CURRENT_PASSWORD" } });
    render(<MemoryRouter><AccountPage provider={provider} /></MemoryRouter>);
    await user.type(await screen.findByLabelText("현재 비밀번호"), "wrong");
    await user.click(screen.getByRole("button", { name: "저장" }));
    const current = screen.getByLabelText("현재 비밀번호");
    expect(await screen.findByText("현재 비밀번호가 올바르지 않습니다.")).toHaveAttribute("id", current.getAttribute("aria-describedby"));
    expect(current).toHaveAttribute("aria-invalid", "true");
    await user.type(current, "1");
    expect(screen.queryByText("현재 비밀번호가 올바르지 않습니다.")).not.toBeInTheDocument();
  });

  it("새 비밀번호와 확인이 다르면 서버에 보내지 않고 확인 칸 아래에 알려 준다", async () => {
    const user = userEvent.setup();
    const provider = new FixtureProvider("LG-38");
    const update = vi.spyOn(provider, "updatePassword");
    render(<MemoryRouter><AccountPage provider={provider} /></MemoryRouter>);
    await user.type(await screen.findByLabelText("현재 비밀번호"), "adguard1234");
    await user.type(screen.getByLabelText("새 비밀번호"), "newpass123");
    await user.type(screen.getByLabelText("새 비밀번호 확인"), "newpass124");
    await user.click(screen.getByRole("button", { name: "저장" }));
    const confirm = screen.getByLabelText("새 비밀번호 확인");
    expect(await screen.findByText("새 비밀번호가 일치하지 않습니다.")).toHaveAttribute("id", confirm.getAttribute("aria-describedby"));
    expect(update).not.toHaveBeenCalled();
  });
});
