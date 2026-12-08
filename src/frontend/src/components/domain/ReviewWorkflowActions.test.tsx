import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { ComponentProps } from "react";
import { ReviewWorkflowActions } from "./ReviewWorkflowActions";
import { ReviewToastProvider } from "../ui/ReviewToast";

describe("ReviewWorkflowActions", () => {
  it("shows only the next action for the recorded first-review result", async () => {
    const onAction = vi.fn();
    const { rerender } = render(<ReviewWorkflowActions reviewId="fixture-review-1" status="first-review-completed" judgment="rejected" role="unknown" onAction={onAction} onClose={vi.fn()} />);

    expect(screen.queryByRole("button", { name: "적합" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "부적합" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "2차 검토 요청" })).toBeInTheDocument();

    rerender(<ReviewWorkflowActions reviewId="fixture-review-1" status="second-review-completed" judgment="rejected" role="unknown" onAction={onAction} onClose={vi.fn()} />);
    expect(screen.getByRole("button", { name: "삭제" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "닫기" })).toBeInTheDocument();

    rerender(<ReviewWorkflowActions reviewId="fixture-review-1" status="first-review-completed" judgment="approved" role="unknown" onAction={onAction} onClose={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "법무팀 검토 요청" })).not.toBeInTheDocument();
    expect(screen.getByText("법무팀 검토함에 자동 접수되었습니다.")).toBeInTheDocument();
  });

  it("does not expose legal decisions to a marketing member", () => {
    render(<ReviewWorkflowActions reviewId="fixture-review-3" status="legal-review" judgment="pending" role="marketing" onAction={vi.fn()} onClose={vi.fn()} />);

    expect(screen.queryByRole("button", { name: "승인" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "반려" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "닫기" })).toBeInTheDocument();
  });

  it("renders only the backend-allowed marketing action", () => {
    const props = {
      reviewId: "revw_001",
      status: "first-review-completed",
      judgment: "approved",
      role: "marketing",
      allowedActions: ["RUN_RA"],
      onAction: vi.fn(),
      onClose: vi.fn(),
    } satisfies ComponentProps<typeof ReviewWorkflowActions>;

    render(<ReviewWorkflowActions {...props} />);

    expect(screen.getByRole("button", { name: "AI 추천 요청" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "법무팀 검토 요청" })).not.toBeInTheDocument();
  });

  it("requires a legal opinion before a legal reviewer can complete the review", async () => {
    const user = userEvent.setup();
    const onAction = vi.fn();
    render(<ReviewToastProvider><ReviewWorkflowActions reviewId="fixture-review-3" status="legal-pending" judgment="pending" role="legal" onAction={onAction} onClose={vi.fn()} /></ReviewToastProvider>);

    await user.click(screen.getByRole("button", { name: "진행 가능" }));
    expect(screen.getByRole("alert")).toHaveTextContent("의견을 입력해 주세요.");
    expect(onAction).not.toHaveBeenCalled();
    await user.type(screen.getByRole("textbox", { name: "의견" }), "문구를 확인했습니다.");
    await user.click(screen.getByRole("button", { name: "진행 가능" }));
    expect(onAction).toHaveBeenCalledWith("complete-legal-continuable", "문구를 확인했습니다.");
  });

  it.each(["legal-pending", "legal-in-progress"] as const)("shows legal outcome actions for %s", async (status) => {
    const user = userEvent.setup();
    const onAction = vi.fn();
    render(<ReviewToastProvider><ReviewWorkflowActions reviewId="fixture-review-3" status={status} judgment="pending" role="legal" onAction={onAction} onClose={vi.fn()} /></ReviewToastProvider>);

    expect(screen.getByRole("button", { name: "보완 필요" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "진행 가능" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "닫기" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "보완 필요" }));
    expect(screen.getByRole("alert")).toHaveTextContent("의견을 입력해 주세요.");
    expect(onAction).not.toHaveBeenCalled();

    await user.type(screen.getByRole("textbox", { name: "의견" }), "보완 후 다시 확인해 주세요.");
    await user.click(screen.getByRole("button", { name: "보완 필요" }));
    expect(onAction).toHaveBeenCalledWith("complete-legal-needs-revision", "보완 후 다시 확인해 주세요.");
  });
});
