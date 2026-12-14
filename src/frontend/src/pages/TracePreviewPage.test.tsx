import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import App from "../App";

afterEach(() => window.history.replaceState({}, "", "/"));

describe("local trace preview", () => {
  it("opens directly with sample records without signing in", async () => {
    window.history.replaceState({}, "", "/trace-preview");
    render(<App />);
    expect(await screen.findByRole("heading", { name: "마케팅 실시간 추론 경로 미리보기" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "지식 그래프 탐색 경로" })).toBeInTheDocument();
    expect(screen.queryByText(/vector_cypher/)).not.toBeInTheDocument();
  });
});
