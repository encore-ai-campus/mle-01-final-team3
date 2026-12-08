import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ToastRegion, type ToastMessage } from "./ToastRegion";
import { ToastContext, type ShowToast } from "./reviewToastContext";

export function ReviewToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<ToastMessage | null>(null);
  const timeout = useRef<ReturnType<typeof setTimeout> | null>(null);
  const sequence = useRef(0);

  useEffect(() => () => { if (timeout.current) clearTimeout(timeout.current); }, []);

  const showToast = useCallback<ShowToast>((tone, message) => {
    if (timeout.current) clearTimeout(timeout.current);
    sequence.current += 1;
    setToast({ id: String(sequence.current), tone, message });
    timeout.current = setTimeout(() => { setToast(null); timeout.current = null; }, 4000);
  }, []);

  return <ToastContext.Provider value={showToast}>{children}<ToastRegion messages={toast ? [toast] : []} /></ToastContext.Provider>;
}
