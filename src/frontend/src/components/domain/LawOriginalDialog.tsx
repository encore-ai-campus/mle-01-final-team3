import { useEffect, useMemo, useRef, useState } from "react";
import { toApiError } from "../../api/errors";
import { lawKindLabel, type LawDetail, type LawRow, type LibraryApi } from "../../api/libraryApi";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { useReviewToast } from "../ui/reviewToastContext";

/** 법령 원문 팝업 (시안 LR-5·6): 같은 조·별표 전체와 목차, [조문 복사].
 * 열 때 그 법령 문서 전체를 한 번 받아 두고, 목차를 누르면 서버에 다시 묻지 않고 바로 바꾼다 (터널 왕복이 길어서). */
export function LawOriginalDialog({ api, provisionId, onClose }: { api: LibraryApi; provisionId: string | null; onClose: () => void }) {
  const { showToast } = useReviewToast();
  const docs = useRef<LawDetail[]>([]); // 이번 화면에서 받은 문서 (다시 열면 바로 보인다)
  const [currentId, setCurrentId] = useState(provisionId);
  const [detail, setDetail] = useState<LawDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setCurrentId(provisionId);
    if (!provisionId) return;
    const cached = docs.current.find((doc) => doc.rows.some((row) => row.provisionId === provisionId));
    if (cached) { setDetail(cached); setError(null); return; }
    let active = true;
    setDetail(null); setError(null);
    api.getLaw(provisionId).then((value) => { docs.current.push(value); if (active) setDetail(value); }).catch((cause) => { if (active) setError(toApiError(cause).message); });
    return () => { active = false; };
  }, [api, provisionId]);

  const view = useMemo(() => (detail && currentId ? documentView(detail, currentId) : null), [detail, currentId]);
  const selected = view?.selected;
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
      {!view && !error ? <p role="status">불러오는 중</p> : null}
      {view && selected ? <div className="law-original">
        {view.toc.length > 1 ? <nav className="law-original__toc" aria-label="목차">
          <b>목차</b>
          {view.toc.map((item) => <button key={item.provisionId} type="button" aria-current={item.groupId === selected.groupId ? "true" : undefined} className={item.groupId === selected.groupId ? "is-on" : undefined} onClick={() => setCurrentId(item.provisionId)}>{item.ref}{item.heading ? <span>{item.heading}</span> : null}</button>)}
        </nav> : null}
        <div className="law-original__body">
          {view.group.map((row) => <p key={row.provisionId} className={`law-original__row law-original__row--d${row.depth}${row.provisionId === selected.provisionId ? " is-selected" : ""}`}>{row.text}</p>)}
          <div className="actions">
            <Button variant="secondary" type="button" onClick={() => { void copy(); }}>조문 복사</Button>
          </div>
        </div>
      </div> : null}
    </Dialog>
  );
}

type Selected = LawRow & { docTitle: string; docKind: LawDetail["provision"]["docKind"] };

/** 문서 줄에서 고른 줄, 같은 조·별표(group), 목차(조·별표마다 번호 있는 첫 줄, 400개까지)를 만든다 */
function documentView(detail: LawDetail, currentId: string): { selected: Selected; group: LawRow[]; toc: LawRow[] } | null {
  const { rows, provision } = detail;
  const index = rows.findIndex((row) => row.provisionId === currentId);
  if (index < 0) return null;
  const row = rows[index];
  let group = rows.filter((item) => item.groupId === row.groupId);
  if (group.length <= 1 && !row.ref) group = rows.slice(Math.max(0, index - 5), index + 11); // 번호 없는 고시 문단은 앞뒤 문단을 함께
  const seen = new Set<string>();
  const toc = rows.filter((item) => item.ref && !seen.has(item.groupId) && seen.add(item.groupId)).slice(0, 400);
  return { selected: { ...row, docTitle: provision.docTitle, docKind: provision.docKind }, group, toc };
}
