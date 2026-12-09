import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { AdminUsersApi } from "../api/adminUsersApi";
import { AdminEmployeesPage, AdminEmployeeFormPage, AdminEmployeeDetailPage } from "./AdminEmployeePages";

const row = { userId: "usr_1", name: "담당자", email: "user@example.com", role: "MARKETING", status: "ACTIVE", lastLoginAt: null } as const;

describe("API administrator pages", () => {
  it("shows backend user fields and opens a detail page", async () => {
    const api = { list: vi.fn().mockResolvedValue({ items: [row], nextCursor: null }) } as unknown as AdminUsersApi;
    render(<MemoryRouter><AdminEmployeesPage api={api} /></MemoryRouter>);
    expect(await screen.findByRole("link", { name: "담당자" })).toHaveAttribute("href", "/employees/usr_1");
    expect(screen.getAllByText("마케팅 담당자").length).toBeGreaterThan(0);
    expect(screen.queryByText("연락처")).not.toBeInTheDocument();
  });

  it("deletes from the edit dialog only after confirmation", async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    const api = { list: vi.fn().mockResolvedValue({ items: [row], nextCursor: null }), delete: vi.fn().mockResolvedValue(undefined) } as unknown as AdminUsersApi;
    render(<MemoryRouter><AdminEmployeesPage api={api} /></MemoryRouter>);
    await user.click(await screen.findByRole("button", { name: "수정" }));
    const dialog = screen.getByRole("dialog", { name: "사용자 정보 수정" });
    const deleteButton = dialog.querySelector<HTMLButtonElement>(".button--danger");
    expect(deleteButton).toHaveTextContent("계정 삭제");
    await user.click(deleteButton!);
    expect(api.delete).not.toHaveBeenCalled();
    await user.click(deleteButton!);
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith("usr_1"));
    expect(await screen.findByText("사용자를 삭제했습니다.")).toBeInTheDocument();
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining("user@example.com"));
    confirm.mockRestore();
  });

  it("creates a user with role and temporary password", async () => {
    const user = userEvent.setup();
    const api = { create: vi.fn().mockResolvedValue(row) } as unknown as AdminUsersApi;
    render(<MemoryRouter initialEntries={["/employees/new"]}><Routes><Route path="/employees/new" element={<AdminEmployeeFormPage api={api} />} /><Route path="/employees/:employeeId" element={<p>등록 완료</p>} /></Routes></MemoryRouter>);
    await user.type(screen.getByLabelText("이름"), "담당자");
    await user.type(screen.getByLabelText("이메일"), "user@example.com");
    await user.type(screen.getByLabelText("임시 비밀번호"), "Abcd1234!");
    await user.click(screen.getByRole("button", { name: "직원 등록" }));
    await waitFor(() => expect(api.create).toHaveBeenCalledWith({ name: "담당자", email: "user@example.com", role: "MARKETING", temporaryPassword: "Abcd1234!" }));
    expect(await screen.findByText("등록 완료")).toBeInTheDocument();
  });

  it("loads user detail from activity and changes status", async () => {
    const user = userEvent.setup();
    const api = { activity: vi.fn().mockResolvedValue({ user: row, items: [], nextCursor: null }), list: vi.fn().mockResolvedValue({ items: [], nextCursor: null }), update: vi.fn().mockResolvedValue({ ...row, status: "INACTIVE" }) } as unknown as AdminUsersApi;
    render(<MemoryRouter initialEntries={["/employees/usr_1"]}><Routes><Route path="/employees/:employeeId" element={<AdminEmployeeDetailPage api={api} />} /></Routes></MemoryRouter>);
    expect(await screen.findByText(/user@example.com/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("상태"), "INACTIVE");
    await user.click(screen.getByRole("button", { name: "변경 저장" }));
    await waitFor(() => expect(api.update).toHaveBeenCalledWith("usr_1", { role: "MARKETING", status: "INACTIVE" }));
  });

  it("keeps deactivation separate from confirmed account deletion", async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    const api = { activity: vi.fn().mockResolvedValue({ user: row, items: [], nextCursor: null }), list: vi.fn().mockResolvedValue({ items: [], nextCursor: null }), delete: vi.fn().mockResolvedValue(undefined) } as unknown as AdminUsersApi;
    render(<MemoryRouter initialEntries={["/employees/usr_1"]}><Routes><Route path="/employees/:employeeId" element={<AdminEmployeeDetailPage api={api} />} /><Route path="/employees" element={<p>직원 목록</p>} /></Routes></MemoryRouter>);
    expect(await screen.findByText(/user@example.com/)).toBeInTheDocument();
    expect(screen.getByText(/비활성화하면 로그인이 제한되며/)).toBeInTheDocument();
    const deleteButton = screen.getByRole("button", { name: "계정 삭제" });
    await user.click(deleteButton);
    expect(api.delete).not.toHaveBeenCalled();
    await user.click(deleteButton);
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith("usr_1"));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining("영구 삭제"));
    expect(await screen.findByText("직원 목록")).toBeInTheDocument();
    confirm.mockRestore();
  });

  it("offers active marketing users as handover targets", async () => {
    const api = {
      activity: vi.fn().mockResolvedValue({ user: row, items: [], nextCursor: null }),
      list: vi.fn().mockResolvedValue({ items: [{ ...row, userId: "usr_2", name: "인계 담당" }], nextCursor: null }),
    } as unknown as AdminUsersApi;
    render(<MemoryRouter initialEntries={["/employees/usr_1"]}><Routes><Route path="/employees/:employeeId" element={<AdminEmployeeDetailPage api={api} />} /></Routes></MemoryRouter>);
    expect(await screen.findByRole("option", { name: "인계 담당" })).toBeInTheDocument();
    expect(api.list).toHaveBeenCalledWith({ role: "MARKETING", status: "ACTIVE", limit: 100 });
  });

  it("filters the activity table through the backend", async () => {
    const user = userEvent.setup();
    const api = { activity: vi.fn().mockResolvedValue({ user: row, items: [{ activityId: "act_1", operation: "LOGIN", targetLabel: null, occurredAt: "2026-12-07T09:00:00+09:00" }], nextCursor: null }), list: vi.fn().mockResolvedValue({ items: [], nextCursor: null }) } as unknown as AdminUsersApi;
    render(<MemoryRouter initialEntries={["/employees/usr_1"]}><Routes><Route path="/employees/:employeeId" element={<AdminEmployeeDetailPage api={api} />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("로그인")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("작업 필터"), "LOGIN,LOGOUT");
    await waitFor(() => expect(api.activity).toHaveBeenLastCalledWith("usr_1", expect.objectContaining({ operation: "LOGIN,LOGOUT", limit: 20 })));
  });
});
