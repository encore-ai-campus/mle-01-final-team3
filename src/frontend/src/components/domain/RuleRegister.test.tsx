import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { RuleRegister } from "./RuleRegister";

describe("보고서의 사내 규칙 한 줄 (자동 초안 상태)", () => {
  it("이 건으로 만든 규칙이 있으면 상태와 보기 링크", () => {
    render(<MemoryRouter><RuleRegister linked={{ ruleId: "rule_1", code: "R-1", status: "ACTIVE" }} /></MemoryRouter>);
    expect(screen.getByText(/사용 중/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "보기" })).toHaveAttribute("href", "/rules?rule=rule_1");
    expect(screen.queryByRole("button")).not.toBeInTheDocument(); // 수동 등록 없음
  });
  it("없으면 언제 생기는지 안내, 예전 백엔드면 아무것도 안 보인다", () => {
    const view = render(<MemoryRouter><RuleRegister linked={null} /></MemoryRouter>);
    expect(screen.getByText("비슷한 의견이 더 모이면 사내 규칙 초안이 자동으로 만들어집니다.")).toBeInTheDocument();
    view.rerender(<MemoryRouter><RuleRegister linked={undefined} /></MemoryRouter>);
    expect(screen.queryByText(/사내 규칙/)).not.toBeInTheDocument();
  });
});
