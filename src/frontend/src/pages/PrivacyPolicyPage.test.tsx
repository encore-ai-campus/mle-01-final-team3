import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { PrivacyPolicyPage } from "./PrivacyPolicyPage";

describe("PrivacyPolicyPage", () => {
  it("displays the provided privacy policy content", () => {
    render(
      <MemoryRouter>
        <PrivacyPolicyPage />
      </MemoryRouter>,
    );

    expect(screen.getByRole("heading", { name: "SK네트웍스 CoSafety 개인정보보호방침" })).toBeInTheDocument();
    expect(screen.getByText("시행일:")).toBeInTheDocument();
    expect(screen.getByText("1. 개인정보의 처리 목적")).toBeInTheDocument();
    expect(screen.getByText(/개인정보 보호책임자\(CPO\):/)).toBeInTheDocument();
  });
});
