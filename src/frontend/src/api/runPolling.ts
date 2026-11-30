import type { ReviewRun } from "./reviewFlowTypes";

export interface PollReviewRunOptions {
  signal?: AbortSignal;
  wait?: (milliseconds: number, signal: AbortSignal) => Promise<void>;
  delays?: number[];
}

export async function pollReviewRun(
  getRun: (runId: string) => Promise<ReviewRun>,
  runId: string,
  options: PollReviewRunOptions = {},
): Promise<ReviewRun> {
  const signal = options.signal ?? new AbortController().signal;
  const wait = options.wait ?? waitFor;
  const delays = options.delays ?? [2000, 4000, 5000];
  let attempt = 0;

  while (true) {
    throwIfAborted(signal);
    const run = await getRun(runId);
    if (run.runStatus === "SUCCEEDED" || run.runStatus === "FAILED") return run;
    const delay = delays[Math.min(attempt, delays.length - 1)] ?? 5000;
    attempt += 1;
    await wait(delay, signal);
  }
}

function waitFor(milliseconds: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(abortError());
      return;
    }
    const timer = window.setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, milliseconds);
    const onAbort = () => {
      window.clearTimeout(timer);
      signal.removeEventListener("abort", onAbort);
      reject(abortError());
    };
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

function throwIfAborted(signal: AbortSignal): void {
  if (signal.aborted) throw abortError();
}

function abortError(): Error {
  const error = new Error("검토 실행 상태 폴링이 취소되었습니다.");
  error.name = "AbortError";
  return error;
}
