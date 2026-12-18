import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { toApiError } from "../api/errors";
import { lawKindLabel, resultLabel, type BundleSummary, type LawKind, type LawSearchResult, type LibraryApi, type LibraryCase, type RuleList } from "../api/libraryApi";
import { LawOriginalDialog } from "../components/domain/LawOriginalDialog";
import { categoryLabel, dotDate } from "../components/domain/reportFormat";
import { PageHeader } from "../components/layout/PageHeader";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { Dialog } from "../components/ui/Dialog";
import { Icon } from "../components/ui/Icon";
import { useReviewToast } from "../components/ui/reviewToastContext";
import { withRouteContext } from "../utils/routeContext";

/** 자료실 (법무만, 시안 LR-1~45). 탭: 법령 원문 검색 / 사례 모아보기 / 사내 검토 규칙 */
export type LibraryTab = "laws" | "cases" | "rules";
const tabs: { id: LibraryTab; label: string; description: string }[] = [
  { id: "laws", label: "법령 원문 검색", description: "법령 원문을 찾고, 애매한 사례를 모아 사내 규칙으로 정리합니다." },
  { id: "cases", label: "사례 모아보기", description: "법무 검토 필요로 넘어온 건을 비슷한 표현끼리 묶어 봅니다." },
  { id: "rules", label: "사내 검토 규칙", description: "사례를 묶어 정한 사내 검토 기준입니다." },
];
const errorText = (cause: unknown) => toApiError(cause).message;
const shortDate = (value?: string | null) => dotDate(value).slice(5);

export function LibraryPage({ api }: { api: LibraryApi }) {
  const { tab = "laws" } = useParams();
  const { search } = useLocation();
  const navigate = useNavigate();
  const current = tabs.find((item) => item.id === tab) ?? tabs[0];
  return <div className="page-stack library-page">
    <PageHeader title="자료실" description={current.description} />
    <div className="library-tabs" role="tablist" aria-label="자료실 메뉴">
      {tabs.map((item) => <button key={item.id} type="button" role="tab" id={`library-tab-${item.id}`} aria-selected={item.id === current.id} aria-controls={`library-panel-${item.id}`} className={item.id === current.id ? "is-on" : undefined} onClick={() => navigate(withRouteContext(`/library/${item.id}`, search))}>{item.label}</button>)}
    </div>
    <div role="tabpanel" id={`library-panel-${current.id}`} aria-labelledby={`library-tab-${current.id}`}>
      {current.id === "laws" ? <LawSearchTab api={api} /> : current.id === "cases" ? <CaseListTab api={api} /> : <RuleListTab api={api} />}
    </div>
  </div>;
}

// ---------- 법령 원문 검색 (LR-1~11) ----------

const kinds: { id: LawKind | ""; label: string }[] = [{ id: "", label: "전체" }, ...(Object.keys(lawKindLabel) as LawKind[]).map((id) => ({ id, label: lawKindLabel[id] }))];
const quickWords = ["효과", "체험기", "의약품", "비교", "제5호"];

function LawSearchTab({ api }: { api: LibraryApi }) {
  const [query, setQuery] = useState("");
  const [applied, setApplied] = useState("");
  const [kind, setKind] = useState<LawKind | "">("");
  const [result, setResult] = useState<LawSearchResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const load = useCallback(async () => {
    if (!applied) { setResult(null); return; }
    setLoading(true); setError(null);
    try { setResult(await api.searchLaws(applied, kind || undefined)); }
    catch (cause) { setError(errorText(cause)); setResult(null); }
    finally { setLoading(false); }
  }, [api, applied, kind]);
  useEffect(() => { void load(); }, [load]);
  const submit = (event: FormEvent) => { event.preventDefault(); setApplied(query.trim()); };
  const pick = (word: string) => { setQuery(word); setApplied(word); };

  return <Card className="library-card">
    <form className="library-search" onSubmit={submit} role="search">
      <label className="inbox-search library-search__box"><Icon name="search" size={16} /><input aria-label="법령 검색" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="단어나 조문 번호로 검색 (예: 효과, 제5호)" /></label>
      <Button type="submit">검색</Button>
    </form>
    <div className="library-chips" role="group" aria-label="법령 종류">
      {kinds.map((item) => <button key={item.id || "all"} type="button" className={kind === item.id ? "is-on" : undefined} aria-pressed={kind === item.id} onClick={() => setKind(item.id)}>{item.label}</button>)}
    </div>
    <div className="library-quick"><span className="inbox-muted">바로 찾기</span>{quickWords.map((word) => <button key={word} type="button" onClick={() => pick(word)}>{word}</button>)}</div>
    {error ? <div role="alert" className="library-state"><strong>법령 자료를 불러오지 못했습니다.</strong><p>{error}</p><Button variant="secondary" onClick={() => { void load(); }}>다시 시도</Button></div> : null}
    {loading ? <p role="status" className="inbox-muted">검색 중</p> : null}
    {!loading && !error && result ? result.total === 0
      ? <div className="library-state"><strong>찾는 조문이 없습니다.</strong><p>더 짧은 단어로 검색해 보세요.</p></div>
      : <>
        <p className="library-count" role="status"><b>{result.total}건</b>을 찾았습니다. 조문을 누르면 원문이 열립니다.{result.total > result.items.length ? ` 앞의 ${result.items.length}건만 보입니다. 검색어를 더 붙여 좁혀 보세요.` : ""}</p>
        <ul className="law-hits">
          {result.items.map((hit) => <li key={hit.provisionId}>
            <button type="button" className="law-hit" onClick={() => setOpenId(hit.provisionId)}>
              <span className="law-hit__head"><b>{hit.ref || hit.docTitle}</b>{hit.heading ? <span className="library-badge">{hit.heading}</span> : null}{hit.rules.some((rule) => rule.status === "REGISTERED") ? <span className="library-badge library-badge--blue">사내 규칙 있음</span> : null}</span>
              <span className="law-hit__text">{hit.text}</span>
              <span className="law-hit__doc"><span className="inbox-muted">{lawKindLabel[hit.docKind]} · {hit.docTitle}</span><span className="law-hit__open">원문 보기</span></span>
            </button>
          </li>)}
        </ul>
      </> : null}
    {!applied && !error ? <div className="library-state"><strong>찾을 단어나 조문 번호를 입력해 주세요.</strong><p>현행 법률·시행령·시행규칙·고시 원문에서 찾습니다.</p></div> : null}
    <LawOriginalDialog api={api} provisionId={openId} onClose={() => setOpenId(null)} onChanged={() => { void load(); }} />
  </Card>;
}

// ---------- 사례 모아보기 (LR-12~24) ----------

function CaseListTab({ api }: { api: LibraryApi }) {
  const navigate = useNavigate();
  const { search } = useLocation();
  const { showToast } = useReviewToast();
  const [query, setQuery] = useState("");
  const [applied, setApplied] = useState("");
  const [bundles, setBundles] = useState<BundleSummary[] | null>(null);
  const [cases, setCases] = useState<LibraryCase[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [dialog, setDialog] = useState<"new" | "put" | null>(null);
  const load = useCallback(async () => {
    setError(null);
    try {
      const [nextBundles, nextCases] = await Promise.all([api.listBundles({ q: applied || undefined }), api.listCases(applied || undefined)]);
      setBundles(nextBundles); setCases(nextCases);
      setSelected((ids) => ids.filter((id) => nextCases.some((item) => item.submissionId === id)));
    } catch (cause) { setError(errorText(cause)); }
  }, [api, applied]);
  useEffect(() => { void load(); }, [load]);
  const toggle = (id: string) => setSelected((ids) => ids.includes(id) ? ids.filter((item) => item !== id) : [...ids, id]);
  const openBundle = (bundle: BundleSummary) => navigate(withRouteContext(bundle.status === "REGISTERED" ? `/library/rules/${bundle.bundleId}` : `/library/bundles/${bundle.bundleId}`, search));
  const drafting = (bundles ?? []).filter((bundle) => bundle.status === "DRAFTING");

  if (error) return <Card className="library-card"><div role="alert" className="library-state"><strong>사례를 불러오지 못했습니다.</strong><p>{error}</p><Button variant="secondary" onClick={() => { void load(); }}>다시 시도</Button></div></Card>;
  if (!bundles || !cases) return <Card className="library-card"><p role="status">불러오는 중</p></Card>;
  const nothing = !applied && bundles.length === 0 && cases.length === 0;
  return <div className="page-stack">
    <form className="library-search" role="search" onSubmit={(event) => { event.preventDefault(); setApplied(query.trim()); }}>
      <label className="inbox-search library-search__box"><Icon name="search" size={16} /><input aria-label="묶음·사례 검색" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="묶음 이름이나 광고 문구로 검색" /></label>
      <Button type="submit" variant="secondary">검색</Button>
    </form>
    {nothing ? <Card className="library-card"><div className="library-state"><strong>법무 검토 필요로 넘어온 사례가 아직 없습니다.</strong><p>AI가 근거를 찾지 못해 ‘법무 검토 필요’ 표시가 붙은 건이 여기에 모입니다.</p></div></Card> : <>
      <section className="library-section" aria-labelledby="bundle-heading">
        <h2 id="bundle-heading">사례 묶음</h2>
        {bundles.length === 0 ? <p className="inbox-muted">{applied ? "검색어에 맞는 묶음이 없습니다." : "사례 묶음이 아직 없습니다. 아래에서 같은 이유로 애매한 건을 골라 묶어 주세요."}</p> :
          <ul className="bundle-grid">{bundles.map((bundle) => <li key={bundle.bundleId}><button type="button" className="bundle-card" onClick={() => openBundle(bundle)}>
            <span className="bundle-card__top"><span className={`library-badge${bundle.status === "REGISTERED" ? " library-badge--green" : " library-badge--blue"}`}>{bundle.status === "REGISTERED" ? "규칙 등록됨" : "해석 작성 중"}</span><span className="inbox-muted">사례 {bundle.caseCount}건</span></span>
            <b>‘{bundle.name}’</b>{bundle.note ? <span className="inbox-muted">{bundle.note}</span> : null}
          </button></li>)}</ul>}
      </section>
      <Card className="library-card">
        <div className="library-card__head">
          <div><h2>아직 묶지 않은 건</h2><p className="inbox-muted">같은 이유로 애매한 건을 골라 하나로 묶어 주세요.</p></div>
          <div className="actions__group"><span className="library-count" aria-live="polite"><b>{selected.length}건</b> 선택함</span><Button variant="secondary" disabled={!selected.length} onClick={() => setDialog("put")}>기존 묶음에 넣기</Button><Button disabled={!selected.length} onClick={() => setDialog("new")}>새 묶음 만들기</Button></div>
        </div>
        {!selected.length && cases.length > 0 ? <p className="field__hint">건을 하나 이상 선택하면 묶을 수 있습니다.</p> : null}
        {cases.length === 0 ? <div className="library-state"><strong>{applied ? "검색어에 맞는 건이 없습니다." : "묶지 않은 건이 없습니다."}</strong>{applied ? null : <p>새로 넘어오는 ‘법무 검토 필요’ 건이 여기에 쌓입니다.</p>}</div> :
          <div className="library-table-wrap"><table className="library-table">
            <thead><tr><th scope="col"><span className="sr-only">선택</span></th><th scope="col">광고 문구</th><th scope="col">제품</th><th scope="col">식품 분류</th><th scope="col">접수일</th><th scope="col">원본</th></tr></thead>
            <tbody>{cases.map((item) => <tr key={item.submissionId} className={selected.includes(item.submissionId) ? "is-selected" : undefined}>
              <td><input type="checkbox" aria-label={`${item.text} 선택`} checked={selected.includes(item.submissionId)} onChange={() => toggle(item.submissionId)} /></td>
              <td className="library-quote">“{item.text}”</td><td>{item.title}</td><td>{categoryLabel[item.productCategory] ?? item.productCategory}</td><td className="inbox-date">{shortDate(item.sentAt)}</td>
              <td><Link to={withRouteContext(`/legal-submissions/${encodeURIComponent(item.submissionId)}`, search)}>보고서</Link></td>
            </tr>)}</tbody>
          </table></div>}
      </Card>
    </>}
    {dialog === "new" ? <NewBundleDialog api={api} submissionIds={selected} onClose={() => setDialog(null)} onDone={(bundle) => { showToast("success", `‘${bundle.name}’ 묶음을 만들었습니다. 해석을 적어 규칙으로 등록해 주세요.`); navigate(withRouteContext(`/library/bundles/${bundle.bundleId}`, search)); }} /> : null}
    {dialog === "put" ? <PutDialog api={api} bundles={drafting} submissionIds={selected} onClose={() => setDialog(null)} onDone={(name, count) => { setDialog(null); setSelected([]); showToast("success", `‘${name}’ 묶음에 ${count}건을 넣었습니다.`); void load(); }} /> : null}
  </div>;
}

function NewBundleDialog({ api, submissionIds, onClose, onDone }: { api: LibraryApi; submissionIds: string[]; onClose: () => void; onDone: (bundle: { bundleId: string; name: string }) => void }) {
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) { setError("묶음 이름을 입력해 주세요."); return; }
    setSaving(true); setError(null);
    try { onDone(await api.createBundle({ name: name.trim(), note: note.trim() || undefined, submissionIds })); }
    catch (cause) { setError(errorText(cause)); }
    finally { setSaving(false); }
  };
  return <Dialog open title="새 묶음 만들기" description={`선택한 ${submissionIds.length}건을 한 묶음으로 만듭니다.`} onClose={onClose}>
    <form className="admin-dialog-form" onSubmit={(event) => { void submit(event); }} noValidate>
      <div className="field"><label htmlFor="bundle-name">묶음 이름</label><input id="bundle-name" value={name} aria-invalid={error ? true : undefined} aria-describedby={error ? "bundle-name-error" : undefined} onChange={(event) => setName(event.target.value)} placeholder="예: 속 편한" maxLength={100} /></div>
      <div className="field"><label htmlFor="bundle-note">묶은 이유 (선택)</label><input id="bundle-note" value={note} onChange={(event) => setNote(event.target.value)} placeholder="예: 소화가 잘된다는 뜻으로 읽히는 표현" maxLength={300} /></div>
      {error ? <p id="bundle-name-error" role="alert" className="field__error">{error}</p> : null}
      <div className="actions"><Button variant="secondary" type="button" onClick={onClose}>닫기</Button><Button type="submit" disabled={saving}>{saving ? "만드는 중…" : "만들기"}</Button></div>
    </form>
  </Dialog>;
}

function PutDialog({ api, bundles, submissionIds, onClose, onDone }: { api: LibraryApi; bundles: BundleSummary[]; submissionIds: string[]; onClose: () => void; onDone: (name: string, count: number) => void }) {
  const [choice, setChoice] = useState(bundles[0]?.bundleId ?? "");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const put = async () => {
    const bundle = bundles.find((item) => item.bundleId === choice);
    if (!bundle) return;
    setSaving(true); setError(null);
    try { await api.addCases(bundle.bundleId, submissionIds); onDone(bundle.name, submissionIds.length); }
    catch (cause) { setError(errorText(cause)); }
    finally { setSaving(false); }
  };
  return <Dialog open title="기존 묶음에 넣기" description={`선택한 ${submissionIds.length}건을 넣을 묶음을 선택해 주세요. 규칙으로 등록된 묶음에는 넣을 수 없습니다.`} onClose={onClose}>
    {bundles.length === 0 ? <div className="note">넣을 수 있는 묶음이 없습니다. [새 묶음 만들기]로 묶어 주세요.</div> :
      <fieldset className="library-pick"><legend className="sr-only">사례 묶음</legend>{bundles.map((bundle) => <label key={bundle.bundleId} className={choice === bundle.bundleId ? "is-checked" : undefined}><input type="radio" name="put-bundle" checked={choice === bundle.bundleId} onChange={() => setChoice(bundle.bundleId)} /><span><b>‘{bundle.name}’</b><small>{bundle.note ? `${bundle.note} · ` : ""}사례 {bundle.caseCount}건</small></span></label>)}</fieldset>}
    {error ? <p role="alert" className="field__error">{error}</p> : null}
    <div className="actions"><Button variant="secondary" type="button" onClick={onClose}>닫기</Button><Button type="button" disabled={!choice || saving} onClick={() => { void put(); }}>{saving ? "넣는 중…" : "넣기"}</Button></div>
  </Dialog>;
}

// ---------- 사내 검토 규칙 (LR-36~45) ----------

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url; link.download = filename;
  document.body.appendChild(link); link.click(); link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function RuleListTab({ api }: { api: LibraryApi }) {
  const { search } = useLocation();
  const { showToast } = useReviewToast();
  const [rules, setRules] = useState<RuleList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [confirmOut, setConfirmOut] = useState<BundleSummary | null>(null);
  const [saving, setSaving] = useState(false);
  const load = useCallback(async () => {
    setError(null);
    try { setRules(await api.listRules()); } catch (cause) { setError(errorText(cause)); }
  }, [api]);
  useEffect(() => { void load(); }, [load]);
  const download = async () => {
    setDownloading(true);
    try {
      saveBlob(await api.downloadTraining(), `cosafy_training_rules_${new Date().toISOString().slice(0, 10).replace(/-/g, "")}.xlsx`);
      showToast("success", `학습 자료를 내려받았습니다. 규칙 ${rules?.trainingCount ?? 0}건이 들어 있습니다.`);
    } catch (cause) { showToast("error", `학습 자료를 내려받지 못했습니다. ${errorText(cause)}`); }
    finally { setDownloading(false); }
  };
  const setTraining = async (rule: BundleSummary, inTraining: boolean) => {
    setSaving(true);
    try {
      await api.setTraining(rule.bundleId, inTraining);
      setConfirmOut(null);
      showToast("success", inTraining ? "AI 학습 자료에 다시 넣었습니다." : "AI 학습 자료에서 뺐습니다. 규칙은 그대로 남습니다.");
      await load();
    } catch (cause) { showToast("error", errorText(cause)); }
    finally { setSaving(false); }
  };

  if (error) return <Card className="library-card"><div role="alert" className="library-state"><strong>규칙을 불러오지 못했습니다.</strong><p>{error}</p><Button variant="secondary" onClick={() => { void load(); }}>다시 시도</Button></div></Card>;
  if (!rules) return <Card className="library-card"><p role="status">불러오는 중</p></Card>;
  return <div className="page-stack">
    <Card className="library-card library-training">
      <div><h2>AI 학습 자료에 규칙 {rules.trainingCount}건이 들어 있습니다</h2><p className="inbox-muted">규칙마다 해석, 이유, 근거 조문, 참고 사례가 함께 담깁니다. 엑셀 파일로 내려받습니다.</p></div>
      <div className="library-training__action"><Button disabled={rules.trainingCount === 0 || downloading} onClick={() => { void download(); }}><Icon name="download" size={16} />{downloading ? "내려받는 중…" : "학습 자료 내려받기"}</Button>{rules.trainingCount === 0 && rules.items.length > 0 ? <span className="field__hint">학습 자료에 넣은 규칙이 없습니다.</span> : null}</div>
    </Card>
    <Card className="library-card">
      {rules.items.length === 0 ? <div className="library-state"><strong>등록된 규칙이 없습니다.</strong><p>사례 모아보기에서 묶음을 만들고 해석을 적어 규칙으로 등록해 주세요.</p></div> :
        <div className="library-table-wrap"><table className="library-table">
          <thead><tr><th scope="col">규칙</th><th scope="col">적용 결과</th><th scope="col">근거 조문</th><th scope="col">AI 학습 자료</th></tr></thead>
          <tbody>{rules.items.map((rule) => <tr key={rule.bundleId}>
            <td><Link className="library-rule-link" to={withRouteContext(`/library/rules/${rule.bundleId}`, search)}>{rule.title}</Link><span className="inbox-muted library-sub">사례 {rule.caseCount}건 · {rule.registeredBy?.name ?? "–"} · {shortDate(rule.registeredAt)}</span></td>
            <td>{rule.result ? <ResultBadge result={rule.result} /> : "–"}</td>
            <td className="library-refs">{rule.provisions.map((p) => p.ref).join(", ") || "–"}</td>
            <td><button type="button" role="switch" aria-checked={rule.inTraining} aria-label={`${rule.title} AI 학습 자료 ${rule.inTraining ? "포함" : "제외"}`} className={`library-switch${rule.inTraining ? " is-on" : ""}`} disabled={saving} onClick={() => { if (rule.inTraining) setConfirmOut(rule); else void setTraining(rule, true); }}><span aria-hidden="true" />{rule.inTraining ? "포함" : "제외"}</button></td>
          </tr>)}</tbody>
        </table></div>}
      <p className="field__hint library-foot">규칙은 지울 수 없고 학습 자료에서 빼기만 할 수 있습니다. 누가 언제 정했는지 기록이 남습니다.</p>
    </Card>
    {confirmOut ? <TrainingOutDialog title={confirmOut.title} saving={saving} onClose={() => setConfirmOut(null)} onConfirm={() => { void setTraining(confirmOut, false); }} /> : null}
  </div>;
}

export function ResultBadge({ result }: { result: "NEEDS_FIX" | "UNSUITABLE" }) {
  return <span className={`library-badge ${result === "UNSUITABLE" ? "library-badge--red" : "library-badge--blue"}`}>{resultLabel[result]}</span>;
}

export function TrainingOutDialog({ title, saving, onClose, onConfirm }: { title: string; saving: boolean; onClose: () => void; onConfirm: () => void }) {
  return <Dialog open title="AI 학습 자료에서 뺄까요?" description="규칙은 그대로 남고, 다음에 내려받는 학습 자료에서만 빠집니다. 언제든 다시 넣을 수 있습니다." onClose={onClose}>
    <div className="marketing-dialog-summary"><b>{title}</b></div>
    <div className="actions"><Button variant="secondary" type="button" onClick={onClose}>닫기</Button><Button type="button" disabled={saving} onClick={onConfirm}>{saving ? "빼는 중…" : "빼기"}</Button></div>
  </Dialog>;
}
