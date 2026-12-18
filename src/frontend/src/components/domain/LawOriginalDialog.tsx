import { useEffect, useState } from "react";
import { toApiError } from "../../api/errors";
import { lawKindLabel, type BundleSummary, type LawDetail, type LibraryApi } from "../../api/libraryApi";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { useReviewToast } from "../ui/reviewToastContext";

/** 법령 원문 팝업 (시안 LR-5~10): 같은 조·별표 전체와 목차, [조문 복사], [사례 묶음에 근거로 추가]. */
export function LawOriginalDialog({ api, provisionId, onClose, onChanged }: { api: LibraryApi; provisionId: string | null; onClose: () => void; onChanged?: () => void }) {
  const { showToast } = useReviewToast();
  const [currentId, setCurrentId] = useState(provisionId);
  const [detail, setDetail] = useState<LawDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);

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

  return <>
    <Dialog open={provisionId !== null && !picking} size="wide" title={selected ? selected.docTitle : "법령 원문"} description={selected ? `${lawKindLabel[selected.docKind]}${selected.heading ? ` · ${selected.heading}` : ""}` : undefined} onClose={onClose}>
      {error ? <div role="alert" className="banner--bad">{error}</div> : null}
      {!detail && !error ? <p role="status">불러오는 중</p> : null}
      {detail && selected ? <div className="law-original">
        {detail.toc.length > 1 ? <nav className="law-original__toc" aria-label="목차">
          <b>목차</b>
          {detail.toc.map((item) => <button key={item.provisionId} type="button" className={detail.group.some((g) => g.provisionId === item.provisionId) ? "is-on" : undefined} onClick={() => setCurrentId(item.provisionId)}>{item.ref}{item.heading ? <span>{item.heading}</span> : null}</button>)}
        </nav> : null}
        <div className="law-original__body">
          {detail.group.map((row) => <p key={row.provisionId} className={`law-original__row law-original__row--d${row.depth}${row.provisionId === selected.provisionId ? " is-selected" : ""}`}>{row.text}</p>)}
          <div className="law-original__rule">
            <b>{selected.ref} 사내 검토 규칙:</b> {selected.rules.length ? selected.rules.map((rule) => `${rule.title}${rule.status === "DRAFTING" ? " (작성 중)" : ""}`).join(", ") : <span className="inbox-muted">없음</span>}
          </div>
          <div className="actions">
            <Button variant="secondary" type="button" onClick={() => { void copy(); }}>조문 복사</Button>
            <Button type="button" onClick={() => setPicking(true)}>사례 묶음에 근거로 추가</Button>
          </div>
        </div>
      </div> : null}
    </Dialog>
    {picking && selected ? <BundlePickDialog api={api} provisionId={selected.provisionId} label={`${selected.docTitle.includes("시행령") ? "시행령 " : ""}${selected.ref}`} onClose={() => setPicking(false)} onDone={(name) => { setPicking(false); showToast("success", `‘${name}’ 묶음에 근거 조문으로 추가했습니다.`); onChanged?.(); if (currentId) void api.getLaw(currentId).then(setDetail).catch(() => undefined); }} /> : null}
  </>;
}

/** [사례 묶음에 근거로 추가] → 묶음 선택 창 (LR-7·9·10). 해석 작성 중인 묶음만 고를 수 있다. */
function BundlePickDialog({ api, provisionId, label, onClose, onDone }: { api: LibraryApi; provisionId: string; label: string; onClose: () => void; onDone: (name: string) => void }) {
  const [bundles, setBundles] = useState<BundleSummary[] | null>(null);
  const [choice, setChoice] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    api.listBundles({ status: "DRAFTING" }).then((items) => { setBundles(items); setChoice(items[0]?.bundleId ?? ""); }).catch((cause) => setError(toApiError(cause).message));
  }, [api]);
  const add = async () => {
    const bundle = bundles?.find((item) => item.bundleId === choice);
    if (!bundle) return;
    setSaving(true); setError(null);
    try { await api.addProvision(bundle.bundleId, provisionId); onDone(bundle.name); }
    catch (cause) { setError(toApiError(cause).message); }
    finally { setSaving(false); }
  };
  return <Dialog open title="근거 조문으로 추가" description={`${label}을(를) 추가할 묶음을 선택해 주세요.`} onClose={onClose}>
    {bundles && bundles.length === 0 ? <div className="note">추가할 사례 묶음이 없습니다. 사례 모아보기에서 묶음을 먼저 만들어 주세요.</div> : null}
    {bundles && bundles.length > 0 ? <fieldset className="library-pick"><legend className="sr-only">사례 묶음</legend>
      {bundles.map((bundle) => <label key={bundle.bundleId} className={choice === bundle.bundleId ? "is-checked" : undefined}><input type="radio" name="pick-bundle" checked={choice === bundle.bundleId} onChange={() => setChoice(bundle.bundleId)} /><span><b>‘{bundle.name}’</b><small>{bundle.note ? `${bundle.note} · ` : ""}사례 {bundle.caseCount}건</small></span></label>)}
    </fieldset> : null}
    {error ? <p role="alert" className="field__error">{error}</p> : null}
    <div className="actions"><Button variant="secondary" type="button" onClick={onClose}>닫기</Button><Button type="button" disabled={!choice || saving} onClick={() => { void add(); }}>{saving ? "추가 중…" : "추가"}</Button></div>
  </Dialog>;
}
