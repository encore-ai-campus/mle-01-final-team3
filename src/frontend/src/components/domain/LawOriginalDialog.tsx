import { useEffect, useState } from "react";
import { toApiError } from "../../api/errors";
import { lawKindLabel, type LawDetail, type LibraryApi } from "../../api/libraryApi";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { useReviewToast } from "../ui/reviewToastContext";

/** 법령 원문 팝업 (시안 LR-5·6): 같은 조·별표 전체와 목차, [조문 복사]. */
export function LawOriginalDialog({ api, provisionId, onClose }: { api: LibraryApi; provisionId: string | null; onClose: () => void }) {
  const { showToast } = useReviewToast();
  const [currentId, setCurrentId] = useState(provisionId);
  const [detail, setDetail] = useState<LawDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { setCurrentId(provisionId); }, [provisionId]);
  useEffect(() => {
    if (!currentId) return;
    let active = true;
    setError(null);
    api.getLaw(currentId).then((value) => { if (active) setDetail(value); }).catch((cause) => { if (active) setError(toApiError(cause).message); });
    return () => { active = false; };
  }, [api, currentId]);

  const selected = detail?.provision;
  const copy = async () => {
    if (!selected) return;
    try {
      await navigator.clipboard.writeText(`${selected.docTitle} ${selected.ref}\n${selected.text}`);
      showToast("success", "조문을 복사했습니다.");
    } catch { showToast("error", "조문을 복사하지 못했습니다. 직접 선택해서 복사해 주세요."); }
  };

  return (
    <Dialog open={provisionId !== null} size="wide" title={selected ? selected.docTitle : "법령 원문"} description={selected ? `${lawKindLabel[selected.docKind]}${selected.heading ? ` · ${selected.heading}` : ""}` : undefined} onClose={onClose}>
      {error ? <div role="alert" className="banner--bad">{error}</div> : null}
      {!detail && !error ? <p role="status">불러오는 중</p> : null}
      {detail && selected ? <div className="law-original">
        {detail.toc.length > 1 ? <nav className="law-original__toc" aria-label="목차">
          <b>목차</b>
          {detail.toc.map((item) => <button key={item.provisionId} type="button" className={detail.group.some((g) => g.provisionId === item.provisionId) ? "is-on" : undefined} onClick={() => setCurrentId(item.provisionId)}>{item.ref}{item.heading ? <span>{item.heading}</span> : null}</button>)}
        </nav> : null}
        <div className="law-original__body">
          {detail.group.map((row) => <p key={row.provisionId} className={`law-original__row law-original__row--d${row.depth}${row.provisionId === selected.provisionId ? " is-selected" : ""}`}>{row.text}</p>)}
          <div className="actions">
            <Button variant="secondary" type="button" onClick={() => { void copy(); }}>조문 복사</Button>
          </div>
        </div>
      </div> : null}
    </Dialog>
  );
}
