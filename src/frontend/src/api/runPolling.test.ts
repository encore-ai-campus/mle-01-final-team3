import { describe, expect, it, vi } from "vitest";
import type { ReviewRun } from "./reviewFlowTypes";
import { pollReviewRun } from "./runPolling";

const running: ReviewRun = { reviewId: "revw_001", runId: "run_001", stage: "AI_SCREENING", runStatus: "RUNNING", attempt: 1, updatedAt: "2026-11-30T10:00:00+09:00", startedAt: "2026-11-30T10:00:00+09:00", finishedAt: null, error: null };
const succeeded: ReviewRun = { ...running, runStatus: "SUCCEEDED", finishedAt: "2026-11-30T10:00:01+09:00" };

describe("pollReviewRun", () => {
  it("polls with backend intervals until a run succeeds", async () => {
    const getRun = vi.fn().mockResolvedValueOnce(running).mockResolvedValueOnce(running).mockResolvedValueOnce(succeeded);
    const wait = vi.fn().mockResolvedValue(undefined);

    await expect(pollReviewRun(getRun, "run_001", { wait })).resolves.toEqual(succeeded);
    expect(wait).toHaveBeenNthCalledWith(1, 2000, expect.any(AbortSignal));
    expect(wait).toHaveBeenNthCalledWith(2, 4000, expect.any(AbortSignal));
  });

  it("returns a failed run without polling again", async () => {
    const failed = { ...running, runStatus: "FAILED" as const, error: { code: "RUN_TIMEOUT", message: "시간 초과", retryable: true } };
    const getRun = vi.fn().mockResolvedValue(failed);
    const wait = vi.fn();

    await expect(pollReviewRun(getRun, "run_001", { wait })).resolves.toEqual(failed);
    expect(wait).not.toHaveBeenCalled();
  });

  it("stops when the caller aborts polling", async () => {
    const controller = new AbortController();
    const wait = vi.fn(async () => controller.abort());

    await expect(pollReviewRun(vi.fn().mockResolvedValue(running), "run_001", { signal: controller.signal, wait })).rejects.toMatchObject({ name: "AbortError" });
  });
});
