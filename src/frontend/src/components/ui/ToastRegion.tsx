import type { ReactNode } from "react";

export interface ToastMessage { id: string; tone: "success" | "error" | "info"; message: string; }

export function ToastRegion({ messages }: { messages: ToastMessage[] }) {
  return <div className="toast-region">{messages.map((toast) => <div key={toast.id} className={`toast toast--${toast.tone}`} role={toast.tone === "error" ? "alert" : "status"}><span className="toast__icon" aria-hidden="true">{toast.tone === "success" ? "✓" : toast.tone === "error" ? "!" : "i"}</span><span>{toast.message}</span></div>)}</div>;
}

export function ToastContent({ children }: { children: ReactNode }) {
  return <span>{children}</span>;
}
