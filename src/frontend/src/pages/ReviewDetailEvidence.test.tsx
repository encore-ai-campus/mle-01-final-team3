import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ReviewDetailPage } from "./ReviewDetailPage";
import { FixtureProvider } from "../api/fixtureProvider";
import { MemoryRouter } from "react-router-dom";

describe("ReviewDetailPage evidence", () => {
  it("shows AI evidence without an unsupported feedback control", async () => {
    window.history.pushState({}, "", "/reviews/fixture-review-1");
    render(<MemoryRouter initialEntries={["/reviews/fixture-review-1"]}><ReviewDetailPage provider={new FixtureProvider()} /></MemoryRouter>);

    expect(await screen.findByRole("heading", { name: "검토 근거" })).toBeInTheDocument();
    expect(screen.queryByText("AI 판정 피드백")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "맞음" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "다름" })).not.toBeInTheDocument();
  });
});
