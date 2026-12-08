import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ReviewToastProvider } from "./ReviewToast";
import { useReviewToast } from "./reviewToastContext";

function Trigger() {
  const { showToast } = useReviewToast();
  return <button onClick={() => showToast("success", "3차 심의 결과가 검토함에 저장되었습니다.")}>완료</button>;
}

describe("ReviewToast", () => {
  afterEach(() => vi.useRealTimers());

  it("shows a bottom success message briefly, then removes it", () => {
    vi.useFakeTimers();
    render(<ReviewToastProvider><Trigger /></ReviewToastProvider>);
    fireEvent.click(screen.getByRole("button", { name: "완료" }));
    expect(screen.getByRole("status")).toHaveTextContent("3차 심의 결과가 검토함에 저장되었습니다.");
    expect(screen.getByRole("status")).toHaveClass("toast--success");
    act(() => vi.advanceTimersByTime(4500));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
