import { cleanLawText } from "./evidenceFormat";
import { useEffect, useMemo, useRef, useState } from "react";
import { toApiError } from "../../api/errors";
import { lawKindLabel, type LawDetail, type LawRow, type LibraryApi } from "../../api/libraryApi";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { useReviewToast } from "../ui/reviewToastContext";

/** 법령 원문 팝업 (시안 LR-5·6): 같은 조·별표 전체와 목차, [조문 복사].
 * 열 때 그 법령 문서 전체를 한 번 받아 두고, 목차를 누르면 서버에 다시 묻지 않고 바로 바꾼다 (터널 왕복이 길어서). */
export function LawOriginalDialog({ api, provisionId, onClose, notFoundText }: { api: LibraryApi; provisionId: string | null; onClose: () => void; /** 자료실에 없는 조문일 때 문구 (보고서에서 열 때) */ notFoundText?: string }) {
  const { showToast } = useReviewToast();
  const docs = useRef<LawDetail[]>([]); // 이번 화면에서 받은 문서 (다시 열면 바로 보인다)
  const [currentId, setCurrentId] = useState(provisionId);
  const [detail, setDetail] = useState<LawDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setCurrentId(provisionId);
    if (!provisionId) return;
    const cached = docs.current.find((doc) => Boolean(findRow(doc.rows, provisionId)));
    if (cached) { setDetail(cached); setError(null); return; }
    let active = true;
    setDetail(null); setError(null);
    api.getLaw(provisionId).then((value) => { docs.current.push(value); if (active) setDetail(value); }).catch((cause) => { if (!active) return; const failure = toApiError(cause); setError(failure.statusCode === 404 && notFoundText ? notFoundText : failure.message); });
    return () => { active = false; };
  }, [api, provisionId, notFoundText]);

  const view = useMemo(() => (detail && currentId ? documentView(detail, currentId) : null), [detail, currentId]);
  const selected = view?.selected;
  const copy = async () => {
    if (!selected) return;
    try {
      await navigator.clipboard.writeText(`${selected.docTitle} ${selected.ref}\n${cleanLawText(selected.text)}`);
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
          {view.toc.map((item) => <button key={item.provisionId} type="button" aria-label={`${item.ref} ${item.heading}`.trim()} aria-current={item.groupId === selected.groupId ? "true" : undefined} className={item.groupId === selected.groupId ? "is-on" : undefined} onClick={() => setCurrentId(item.provisionId)}>{item.ref}{item.heading ? <span>{item.heading}</span> : null}</button>)}
        </nav> : null}
        <div className="law-original__body">
          {view.group.map((row) => <p key={row.provisionId} className={`law-original__row law-original__row--d${row.depth}${row.provisionId === selected.provisionId ? " is-selected" : ""}`}>{cleanLawText(row.text)}</p>)}
          <div className="actions">
            <Button variant="secondary" type="button" onClick={() => { void copy(); }}>조문 복사</Button>
          </div>
        </div>
      </div> : null}
    </Dialog>
  );
}

/** 조문 ID로 줄을 찾는다. 별표 전체를 가리키는 ID면 그 별표의 첫 줄 */
const findRow = (rows: LawRow[], id: string) => rows.find((row) => row.provisionId === id) ?? rows.find((row) => row.groupId === id);

type Selected = LawRow & { docTitle: string; docKind: LawDetail["provision"]["docKind"] };

/** 문서 줄에서 고른 줄, 같은 조·별표(group), 목차(조·별표마다 번호 있는 첫 줄, 400개까지)를 만든다 */
function documentView(detail: LawDetail, currentId: string): { selected: Selected; group: LawRow[]; toc: LawRow[] } | null {
  const { rows, provision } = detail;
  const row = findRow(rows, currentId);
  if (!row) return null;
  const index = rows.indexOf(row);
  let group = rows.filter((item) => item.groupId === row.groupId);
  if (group.length <= 1 && !row.ref) group = rows.slice(Math.max(0, index - 5), index + 11); // 번호 없는 고시 문단은 앞뒤 문단을 함께
  const seen = new Set<string>();
  const toc = rows.filter((item) => item.ref && !seen.has(item.groupId) && seen.add(item.groupId)).slice(0, 400);
  return { selected: { ...row, docTitle: provision.docTitle, docKind: provision.docKind }, group, toc };
}
