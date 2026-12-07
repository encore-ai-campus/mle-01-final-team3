import { useCallback, useEffect, useState } from "react";
import type { DataState } from "../types/domain";

export function useDataState<T>(load: () => Promise<DataState<T>>, preserveReadyOnRetry = false): [DataState<T>, () => void] {
  const [state, setState] = useState<DataState<T>>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  const retry = useCallback(() => setAttempt((value) => value + 1), []);

  useEffect(() => {
    let active = true;
    setState((current) => preserveReadyOnRetry && current.status === "ready" ? current : { status: "loading" });
    void load().then((nextState) => { if (active) setState(nextState); });
    return () => { active = false; };
  }, [attempt, load, preserveReadyOnRetry]);

  return [state, retry];
}
