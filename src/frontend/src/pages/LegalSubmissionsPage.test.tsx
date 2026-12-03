import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider } from "../api/apiProvider";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import { LegalSubmissionsPage } from "./LegalSubmissionsPage";

describe("LegalSubmissionsPage", () => {
  it("keeps the submission list area when the API request fails", async () => {
    const reviewFlow = { listLegalSubmissions: vi.fn().mockRejectedValue(new TypeError("Failed to fetch")) } as unknown as ReviewFlowApi;
    render(<MemoryRouter><LegalSubmissionsPage provider={new ApiProvider({ reviewFlow })} /></MemoryRouter>);

    expect(await screen.findByText("데이터를 불러오지 못했습니다.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "제출 목록" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  });
});
