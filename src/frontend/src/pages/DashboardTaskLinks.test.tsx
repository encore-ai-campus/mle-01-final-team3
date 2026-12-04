import { render, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { DataProvider } from "../types/api";
import type { ReviewFlowApi } from "../api/reviewFlowApi";
import { ReviewsPage } from "./ReviewsPage";
import { LegalSubmissionsPage } from "./LegalSubmissionsPage";

describe("dashboard task links", () => {
  it("applies the recommendation task action when opening the reviews page", async () => {
    const listReviews = vi.fn().mockResolvedValue({ status: "ready", data: [] });
    const provider = { listReviews } as unknown as DataProvider;

    render(<MemoryRouter initialEntries={["/reviews?action=RECHECK_SUGGESTION"]}><Routes><Route path="/reviews" element={<ReviewsPage provider={provider} />} /></Routes></MemoryRouter>);

    await waitFor(() => expect(listReviews).toHaveBeenCalledWith(expect.objectContaining({ action: "RECHECK_SUGGESTION" })));
  });

  it("applies legal dashboard filters when opening the legal submissions page", async () => {
    const listLegalSubmissions = vi.fn().mockResolvedValue({ items: [], nextCursor: null });
    const reviewFlow = { listLegalSubmissions } as unknown as ReviewFlowApi;
    const provider = { reviewFlow } as unknown as DataProvider;

    render(<MemoryRouter initialEntries={["/legal-submissions?status=IN_REVIEW&reviewer=ME&decidedPeriod=TODAY"]}><Routes><Route path="/legal-submissions" element={<LegalSubmissionsPage provider={provider} />} /></Routes></MemoryRouter>);

    await waitFor(() => expect(listLegalSubmissions).toHaveBeenCalledWith({ status: "IN_REVIEW", reviewer: "ME", decidedPeriod: "TODAY", cursor: undefined, limit: 100 }));
  });
});
