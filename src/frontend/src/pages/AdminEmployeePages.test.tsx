import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { AdminUsersApi } from "../api/adminUsersApi";
import { ReviewToastProvider } from "../components/ui/ReviewToast";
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

  it("filters users on every keystroke, even mid-composition", async () => {
    const other = { ...row, userId: "usr_2", name: "홍길동", email: "hong@example.com" };
    const api = { list: vi.fn().mockResolvedValue({ items: [row, other], nextCursor: null }) } as unknown as AdminUsersApi;
    render(<MemoryRouter><AdminEmployeesPage api={api} /></MemoryRouter>);
    expect(await screen.findByRole("link", { name: "담당자" })).toBeInTheDocument();
    const search = screen.getByRole("textbox", { name: "이름·이메일 검색" });
    fireEvent.change(search, { target: { value: "ㅎ" } });
    expect(screen.getByRole("link", { name: "홍길동" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "담당자" })).not.toBeInTheDocument();
    fireEvent.change(search, { target: { value: "hong@" } });
    expect(screen.getByRole("link", { name: "홍길동" })).toBeInTheDocument();
    expect(api.list).toHaveBeenCalledTimes(1);
  });

  it("shows 10 users per page with page numbers", async () => {
    const many = Array.from({ length: 12 }, (_, index) => ({ ...row, userId: `usr_${index}`, name: `사용자${String(index).padStart(2, "0")}` }));
    const api = { list: vi.fn().mockResolvedValue({ items: many, nextCursor: null }) } as unknown as AdminUsersApi;
    render(<MemoryRouter><AdminEmployeesPage api={api} /></MemoryRouter>);
    expect(await screen.findByRole("link", { name: "사용자00" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "사용자10" })).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "2페이지" }));
    expect(screen.getByRole("link", { name: "사용자10" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "사용자00" })).not.toBeInTheDocument();
  });

  it("deletes from the edit dialog only after confirmation", async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    const api = { list: vi.fn().mockResolvedValue({ items: [row], nextCursor: null }), delete: vi.fn().mockResolvedValue(undefined) } as unknown as AdminUsersApi;
    render(<ReviewToastProvider><MemoryRouter><AdminEmployeesPage api={api} /></MemoryRouter></ReviewToastProvider>);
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

  it("asks for a marketing receiver when deletion needs a handover, then deletes", async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const handoverError = { kind: "http", message: "넘겨야 할 건이 있습니다.", statusCode: 409, code: "HANDOVER_REQUIRED", details: { code: "HANDOVER_REQUIRED", details: { openReviews: 3, inReviewSubmissions: 0 } } };
    const other = { ...row, userId: "usr_2", name: "받는 담당자", email: "b@example.com" };
    const api = {
      list: vi.fn().mockResolvedValueOnce({ items: [row], nextCursor: null }).mockResolvedValue({ items: [row, other], nextCursor: null }),
      delete: vi.fn().mockRejectedValueOnce(handoverError).mockResolvedValue(undefined),
      handover: vi.fn().mockResolvedValue({ handedOverReviews: 3, releasedSubmissions: 0 }),
    } as unknown as AdminUsersApi;
    render(<ReviewToastProvider><MemoryRouter><AdminEmployeesPage api={api} /></MemoryRouter></ReviewToastProvider>);
    await user.click(await screen.findByRole("button", { name: "수정" }));
    await user.click(screen.getByRole("dialog", { name: "사용자 정보 수정" }).querySelector<HTMLButtonElement>(".button--danger")!);
    const dialog = await screen.findByRole("dialog", { name: "업무 인계" });
    expect(dialog).toHaveTextContent("진행 중 3건");
    expect(await screen.findByRole("option", { name: /받는 담당자/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "인계 후 삭제" }));
    await waitFor(() => expect(api.handover).toHaveBeenCalledWith("usr_1", "usr_2"));
    await waitFor(() => expect(api.delete).toHaveBeenCalledTimes(2));
    expect(await screen.findByText("업무를 넘기고 사용자를 삭제했습니다.")).toBeInTheDocument();
    confirm.mockRestore();
  });

  it("explains that legal reports go back to the queue before deactivation", async () => {
    const user = userEvent.setup();
    const legalRow = { ...row, role: "LEGAL" } as const;
    const handoverError = { kind: "http", message: "넘겨야 할 건이 있습니다.", statusCode: 409, code: "HANDOVER_REQUIRED", details: { code: "HANDOVER_REQUIRED", details: { openReviews: 0, inReviewSubmissions: 2 } } };
    const api = {
      list: vi.fn().mockResolvedValue({ items: [legalRow], nextCursor: null }),
      update: vi.fn().mockRejectedValueOnce(handoverError).mockResolvedValue({ ...legalRow, status: "INACTIVE" }),
      handover: vi.fn().mockResolvedValue({ handedOverReviews: 0, releasedSubmissions: 2 }),
    } as unknown as AdminUsersApi;
    render(<MemoryRouter><AdminEmployeesPage api={api} /></MemoryRouter>);
    await user.click(await screen.findByRole("button", { name: "수정" }));
    await user.click(screen.getByLabelText("비활성"));
    await user.click(screen.getByRole("button", { name: "저장" }));
    const dialog = await screen.findByRole("dialog", { name: "검토 중인 보고서가 있어요" });
    expect(dialog).toHaveTextContent("‘검토 대기’로 돌아갑니다");
    expect(screen.queryByLabelText("받을 담당자")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "되돌리고 비활성화" }));
    await waitFor(() => expect(api.handover).toHaveBeenCalledWith("usr_1", undefined));
    await waitFor(() => expect(api.update).toHaveBeenLastCalledWith("usr_1", { role: "LEGAL", status: "INACTIVE" }));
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

  it("shows only the profile and activity log on the detail page", async () => {
    const api = { activity: vi.fn().mockResolvedValue({ user: row, items: [], nextCursor: null }) } as unknown as AdminUsersApi;
    render(<MemoryRouter initialEntries={["/employees/usr_1"]}><Routes><Route path="/employees/:employeeId" element={<AdminEmployeeDetailPage api={api} />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("user@example.com")).toBeInTheDocument();
    expect(screen.getByLabelText("구분 필터")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "계정 삭제" })).not.toBeInTheDocument();
    expect(screen.queryByText("직원 정보 수정")).not.toBeInTheDocument();
  });

  it("shows a group tag for each activity", async () => {
    const items = [
      { activityId: "log_1", operation: "LOGIN", targetLabel: null, occurredAt: "2026-12-24T10:00:00+09:00" },
      { activityId: "log_2", operation: "LEGAL_OPINION_SENT", targetLabel: "광고 1", occurredAt: "2026-12-24T11:00:00+09:00" },
    ];
    const api = { activity: vi.fn().mockResolvedValue({ user: row, items, nextCursor: null }) } as unknown as AdminUsersApi;
    render(<MemoryRouter initialEntries={["/employees/usr_1"]}><Routes><Route path="/employees/:employeeId" element={<AdminEmployeeDetailPage api={api} />} /></Routes></MemoryRouter>);
    expect(await screen.findByRole("columnheader", { name: "구분" })).toBeInTheDocument();
    const table = within(screen.getByRole("table"));
    expect(table.getByText("계정")).toHaveClass("activity-group--account");
    expect(table.getByText("법무")).toHaveClass("activity-group--legal");
  });

  it("shows the current name for user targets, and hides deleted users' names", async () => {
    const items = [
      { activityId: "log_1", operation: "USER_CREATED", targetLabel: "usr_1", occurredAt: "2026-12-24T10:00:00+09:00" },
      { activityId: "log_2", operation: "USER_DELETED", targetLabel: "usr_9", occurredAt: "2026-12-24T11:00:00+09:00" },
    ];
    const api = { activity: vi.fn().mockResolvedValue({ user: row, items, nextCursor: null }), list: vi.fn().mockResolvedValue({ items: [row], nextCursor: null }) } as unknown as AdminUsersApi;
    render(<MemoryRouter initialEntries={["/employees/usr_1"]}><Routes><Route path="/employees/:employeeId" element={<AdminEmployeeDetailPage api={api} />} /></Routes></MemoryRouter>);
    const table = within(await screen.findByRole("table"));
    expect(await table.findByText("담당자")).toBeInTheDocument();
    expect(table.getByText("삭제된 사용자")).toBeInTheDocument();
    expect(table.getByText("usr_9")).toBeInTheDocument();
  });

  it("filters the activity table through the backend", async () => {
    const user = userEvent.setup();
    const api = { activity: vi.fn().mockResolvedValue({ user: row, items: [{ activityId: "act_1", operation: "LOGIN", targetLabel: null, occurredAt: "2026-12-07T09:00:00+09:00" }], nextCursor: null }), list: vi.fn().mockResolvedValue({ items: [], nextCursor: null }) } as unknown as AdminUsersApi;
    render(<MemoryRouter initialEntries={["/employees/usr_1"]}><Routes><Route path="/employees/:employeeId" element={<AdminEmployeeDetailPage api={api} />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("로그인")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("구분 필터"), "LOGIN,LOGOUT");
    await waitFor(() => expect(api.activity).toHaveBeenLastCalledWith("usr_1", expect.objectContaining({ operation: "LOGIN,LOGOUT", limit: 20 })));
    await user.selectOptions(screen.getByLabelText("구분 필터"), "LEGAL_SENT,LEGAL_OPINION_SENT");
    await waitFor(() => expect(api.activity).toHaveBeenLastCalledWith("usr_1", expect.objectContaining({ operation: "LEGAL_SENT,LEGAL_OPINION_SENT" })));
  });
});
