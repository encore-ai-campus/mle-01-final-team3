import { useState } from "react";
import { toApiError } from "../../api/errors";
import type { LibraryApi } from "../../api/libraryApi";
import { useReviewToast } from "../ui/reviewToastContext";
import { LawOriginalDialog } from "./LawOriginalDialog";

/** 근거 조문 이름("법령 이름 + 조문 번호"). 누르면 자료실 원문이 열린다 */
export function LawRefLinks({ api, refs }: { api: LibraryApi; refs: string[] }) {
  const { showToast } = useReviewToast();
  const [openId, setOpenId] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const open = async (ref: string) => {
    setPending(true);
    try { setOpenId(await api.findLaw(ref)); } catch (cause) {
      const error = toApiError(cause);
      showToast("error", error.statusCode === 404 ? "자료실에 원문이 없는 조문입니다." : error.message);
    } finally { setPending(false); }
  };
  if (!refs.length) return <>–</>;
  return <>
    <span className="law-refs">{refs.map((ref) => <button key={ref} type="button" className="law-ref" disabled={pending} onClick={() => void open(ref)}>{ref}</button>)}</span>
    <LawOriginalDialog api={api} provisionId={openId} onClose={() => setOpenId(null)} />
  </>;
}
