import { createContext, useContext } from "react";
import type { ToastMessage } from "./ToastRegion";

export type ShowToast = (tone: ToastMessage["tone"], message: string) => void;
export const ToastContext = createContext<ShowToast>(() => undefined);

export function useReviewToast() {
  return { showToast: useContext(ToastContext) };
}
