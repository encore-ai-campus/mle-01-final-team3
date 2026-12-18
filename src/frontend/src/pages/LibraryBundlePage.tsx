import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { toApiError } from "../api/errors";
import { lawKindLabel, resultLabel, type BundleDetail, type BundleDraft, type LibraryApi, type LibraryCase, type RuleResult } from "../api/libraryApi";
import { LawOriginalDialog } from "../components/domain/LawOriginalDialog";
import { categoryLabel, dotDate } from "../components/domain/reportFormat";
import { PageHeader } from "../components/layout/PageHeader";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { Dialog } from "../components/ui/Dialog";
import { useReviewToast } from "../components/ui/reviewToastContext";
import { withRouteContext } from "../utils/routeContext";
import { ResultBadge, TrainingOutDialog } from "./LibraryPage";

/** 묶음 열기 → 규칙 만들기 (LR-25~35), 규칙 상세 (LR-38~39). 등록된 묶음이면 규칙 상세로 보여 준다. */
const errorText = (cause: unknown) => toApiError(cause).message;
const shortDate = (value?: string | null) => dotDate(value).slice(5);
const eventLabel: Record<string, string> = { CREATED: "사례 묶음을 만들었습니다", CASES_ADDED: "사례를 더 넣었습니다", CASE_REMOVED: "사례를 뺐습니다", REGISTERED: "규칙으로 등록했습니다", TRAINING_ON: "AI 학습 자료에 넣었습니다", TRAINING_OFF: "AI 학습 자료에서 뺐습니다" };
const fieldLabel: Record<string, string> = { expression: "표현", meaning: "해석", reason: "그렇게 보는 이유", result: "적용 결과", provisionIds: "근거 조문", cases: "묶인 사례" };

interface Form { expression: string; meaning: string; reason: string; result: RuleResult | null; provisionIds: string[]; inTraining: boolean }
const formOf = (b: BundleDetail): Form => ({ expression: b.expression ?? "", meaning: b.meaning ?? "", reason: b.reason ?? "", result: b.result, provisionIds: b.provisions.map((p) => p.provisionId), inTraining: b.inTraining });
const sameForm = (a: Form, b: Form) => JSON.stringify(a) === JSON.stringify(b);

export function LibraryBundlePage({ api }: { api: LibraryApi }) {
  const { bundleId = "" } = useParams();
  const [bundle, setBundle] = useState<BundleDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    setError(null);
    try { setBundle(await api.getBundle(bundleId)); } catch (cause) { setError(errorText(cause)); }
  }, [api, bundleId]);
  useEffect(() => { void load(); }, [load]);
  if (error) return <div className="page-stack"><div role="alert" className="banner--bad">{error}</div></div>;
  if (!bundle) return <p role="status">불러오는 중</p>;
  return bundle.status === "REGISTERED" ? <RuleDetail api={api} bundle={bundle} onChange={setBundle} /> : <BundleEditor api={api} bundle={bundle} onChange={setBundle} />;
}

function CaseTable({ cases, onRemove }: { cases: LibraryCase[]; onRemove?: (item: LibraryCase) => void }) {
  const { search } = useLocation();
  return <div className="library-table-wrap"><table className="library-table">
    <thead><tr><th scope="col">광고 문구</th><th scope="col">제품</th><th scope="col">식품 분류</th><th scope="col">접수일</th><th scope="col">원본</th>{onRemove ? <th scope="col"><span className="sr-only">묶음에서</span></th> : null}</tr></thead>
    <tbody>{cases.map((item) => <tr key={item.submissionId}>
      <td className="library-quote">“{item.text}”</td><td>{item.title}</td><td>{categoryLabel[item.productCategory] ?? item.productCategory}</td><td className="inbox-date">{shortDate(item.sentAt)}</td>
      <td><Link to={withRouteContext(`/legal-submissions/${encodeURIComponent(item.submissionId)}`, search)}>보고서</Link></td>
      {onRemove ? <td><Button variant="ghost" type="button" onClick={() => onRemove(item)} aria-label={`“${item.text}” 묶음에서 빼기`}>빼기</Button></td> : null}
    </tr>)}</tbody>
  </table></div>;
}

// ---------- 해석 작성 중 ----------

function BundleEditor({ api, bundle, onChange }: { api: LibraryApi; bundle: BundleDetail; onChange: (bundle: BundleDetail) => void }) {
  const navigate = useNavigate();
  const { search } = useLocation();
  const { showToast } = useReviewToast();
  const [form, setForm] = useState<Form>(() => formOf(bundle));
  const [saved, setSaved] = useState<Form>(() => formOf(bundle));
  const [missing, setMissing] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<"more" | "ask" | "leave" | null>(null);
  const [removing, setRemoving] = useState<LibraryCase | null>(null);
  const [lawId, setLawId] = useState<string | null>(null);
  const dirty = !sameForm(form, saved);
  const listPath = withRouteContext("/library/cases", search);
  const provisions = form.provisionIds.map((id) => bundle.provisions.find((p) => p.provisionId === id)).filter((p) => p !== undefined);

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  /** 서버가 준 새 묶음으로 바꾼다. 화면에서 고치던 칸은 그대로 두고, 근거 조문만 서버 목록을 따른다. */
  const refresh = (next: BundleDetail, keepEdits = true) => {
    onChange(next);
    const fresh = formOf(next);
    setSaved(fresh);
    setForm((current) => keepEdits ? { ...current, provisionIds: fresh.provisionIds } : fresh);
  };
  const draft = (): BundleDraft => ({ expression: form.expression, meaning: form.meaning, reason: form.reason, result: form.result, provisionIds: form.provisionIds, inTraining: form.inTraining });
  const set = <K extends keyof Form>(key: K, value: Form[K]) => { setForm((current) => ({ ...current, [key]: value })); setMissing((fields) => fields.filter((field) => field !== (key === "provisionIds" ? "provisionIds" : key))); };

  const save = async () => {
    setBusy(true); setError(null);
    try { refresh(await api.saveBundle(bundle.bundleId, draft()), false); showToast("success", "임시 저장했습니다."); }
    catch (cause) { setError(errorText(cause)); }
    finally { setBusy(false); }
  };
  const askRegister = () => {
    const empty = [...(form.expression.trim() ? [] : ["expression"]), ...(form.meaning.trim() ? [] : ["meaning"]), ...(form.reason.trim() ? [] : ["reason"]), ...(form.result ? [] : ["result"]), ...(form.provisionIds.length ? [] : ["provisionIds"]), ...(bundle.cases.length ? [] : ["cases"])];
    setMissing(empty);
    if (empty.length) { setError(`빈칸을 채워 주세요: ${empty.map((field) => fieldLabel[field]).join(", ")}`); return; }
    setError(null); setDialog("ask");
  };
  const register = async () => {
    setBusy(true); setError(null);
    try {
      await api.registerBundle(bundle.bundleId, draft());
      setSaved(form);
      showToast("success", "규칙으로 등록했습니다.");
      navigate(withRouteContext("/library/rules", search));
    } catch (cause) {
      const apiError = toApiError(cause);
      const fields = (apiError.fieldErrors ?? []).map((item) => (item as { field?: string }).field).filter((field): field is string => typeof field === "string");
      setDialog(null); setMissing(fields);
      setError(`규칙을 등록하지 못했습니다. ${apiError.message} 작성한 내용은 그대로 남아 있습니다.`);
    } finally { setBusy(false); }
  };
  const remove = async (item: LibraryCase) => {
    setBusy(true);
    try { refresh(await api.removeCase(bundle.bundleId, item.submissionId)); setRemoving(null); showToast("success", "묶음에서 뺐습니다. ‘아직 묶지 않은 건’으로 돌아갑니다."); }
    catch (cause) { showToast("error", errorText(cause)); }
    finally { setBusy(false); }
  };
  const back = () => { if (dirty) setDialog("leave"); else navigate(listPath); };
  const preview = form.expression.trim() && form.meaning.trim() ? `‘${form.expression.trim()}’은(는) ${form.meaning.trim()}(으)로 봅니다.` : "해석을 적으면 규칙 문장이 표시됩니다.";
  const invalid = (field: string) => missing.includes(field) ? true : undefined;

  return <div className="page-stack library-bundle">
    <PageHeader back={{ label: "사례 모아보기로", href: listPath, onClick: back }} title={`‘${bundle.name}’ 사례 묶음`} description="사례를 확인하고 해석을 적으면 사내 광고 검토 규칙이 됩니다." />
    <p className="library-meta"><span className="library-badge library-badge--blue">해석 작성 중</span><span className="inbox-muted">{bundle.createdBy?.name ?? "–"} · {dotDate(bundle.createdAt)} 시작</span></p>
    {error ? <div role="alert" className="banner--bad">{error}</div> : null}

    <Card className="library-card">
      <div className="library-card__head"><h2><span className="library-step">1</span>묶인 사례 {bundle.cases.length}건</h2><Button variant="secondary" onClick={() => setDialog("more")}>사례 더 넣기</Button></div>
      {bundle.cases.length ? <CaseTable cases={bundle.cases} onRemove={setRemoving} /> : <p className={missing.includes("cases") ? "field__error" : "inbox-muted"}>묶인 사례가 없습니다. [사례 더 넣기]로 넣어 주세요.</p>}
    </Card>

    <Card className="library-card">
      <h2><span className="library-step">2</span>사내 해석</h2>
      <div className="library-sentence">
        <label className="sr-only" htmlFor="rule-expression">표현</label>
        <input id="rule-expression" value={form.expression} aria-invalid={invalid("expression")} onChange={(event) => set("expression", event.target.value)} placeholder="표현 (예: 속 편한)" maxLength={200} />
        <span>은(는)</span>
        <label className="sr-only" htmlFor="rule-meaning">해석</label>
        <input id="rule-meaning" value={form.meaning} aria-invalid={invalid("meaning")} onChange={(event) => set("meaning", event.target.value)} placeholder="해석 (예: 소화 증상을 개선하는 효과)" maxLength={300} />
        <span>(으)로 해석될 필요가 있다.</span>
      </div>
      <fieldset className="library-result" aria-invalid={invalid("result")}>
        <legend>이 표현이 나오면</legend>
        {(["NEEDS_FIX", "UNSUITABLE"] as RuleResult[]).map((value) => <label key={value} className={form.result === value ? "is-checked" : undefined}><input type="radio" name="rule-result" checked={form.result === value} onChange={() => set("result", value)} />{value === "NEEDS_FIX" ? "보완 필요로 알리기" : "부적합으로 보기"}</label>)}
        <p className="field__hint">사내 규칙은 법보다 엄격하게만 정할 수 있습니다. 그래서 ‘적합’은 고를 수 없습니다.</p>
      </fieldset>
      <div className="field"><label htmlFor="rule-reason">그렇게 보는 이유</label><textarea id="rule-reason" value={form.reason} aria-invalid={invalid("reason")} onChange={(event) => set("reason", event.target.value)} maxLength={2000} placeholder="소비자가 어떻게 받아들일 수 있는지 적어 주세요." /></div>
      <div className="field"><span>근거 조문</span>
        {provisions.length ? <ul className="library-provisions">{provisions.map((p) => <li key={p.provisionId}>
          <button type="button" className="library-provision" onClick={() => setLawId(p.provisionId)}><b>{p.docTitle} {p.ref}</b>{p.text ? <span>{p.text}</span> : null}</button>
          <Button variant="ghost" type="button" aria-label={`${p.ref} 근거 조문에서 빼기`} onClick={() => set("provisionIds", form.provisionIds.filter((id) => id !== p.provisionId))}>빼기</Button>
        </li>)}</ul> : <p className={missing.includes("provisionIds") ? "field__error" : "inbox-muted"}>근거 조문이 없습니다.</p>}
        <Link className="button button--secondary library-find-law" to={withRouteContext("/library/laws", search)} onClick={(event) => { if (dirty) { event.preventDefault(); setDialog("leave"); } }}>법령 원문에서 찾아 추가</Link>
        <span className="field__hint">법령 원문 검색에서 조문을 열고 [사례 묶음에 근거로 추가]를 누르면 이 묶음에 들어옵니다.</span>
      </div>
    </Card>

    <Card className="library-card">
      <h2><span className="library-step">3</span>규칙으로 등록</h2>
      <p className="inbox-muted">등록하면 이렇게 저장되고, AI 학습 자료에도 같은 내용이 들어갑니다.</p>
      <div className="library-preview">
        <span className="inbox-muted">사내 광고 검토 규칙</span>
        <b>{preview}</b>
        {form.reason.trim() ? <p>{form.reason.trim()}</p> : null}
        <dl><div><dt>적용 결과</dt><dd>{form.result ? resultLabel[form.result] : "–"}</dd></div><div><dt>근거 조문</dt><dd>{provisions.map((p) => p.ref).join(", ") || "–"}</dd></div><div><dt>참고 사례</dt><dd>{bundle.cases.length}건</dd></div></dl>
      </div>
      <label className="library-check"><input type="checkbox" checked={form.inTraining} onChange={(event) => set("inTraining", event.target.checked)} />AI 학습 자료에 넣기<span className="field__hint">나중에 사내 검토 규칙 화면에서 뺄 수 있습니다.</span></label>
      <div className="actions"><Button variant="secondary" disabled={busy} onClick={() => { void save(); }}>임시 저장</Button><Button disabled={busy} onClick={askRegister}>규칙으로 등록</Button></div>
    </Card>

    {dialog === "more" ? <MoreCasesDialog api={api} bundle={bundle} onClose={() => setDialog(null)} onDone={(next, count) => { setDialog(null); refresh(next); showToast("success", `사례 ${count}건을 넣었습니다.`); }} /> : null}
    {dialog === "ask" ? <Dialog open title="규칙으로 등록할까요?" description="등록한 규칙은 지울 수 없고 AI 학습 자료에서만 뺄 수 있습니다." onClose={() => setDialog(null)}>
      <div className="marketing-dialog-summary library-ask"><b>{preview}</b><span>{form.result ? resultLabel[form.result] : ""} · {provisions.map((p) => p.ref).join(", ")} · 사례 {bundle.cases.length}건 · AI 학습 자료 {form.inTraining ? "포함" : "제외"}</span></div>
      <div className="actions"><Button variant="secondary" type="button" onClick={() => setDialog(null)}>닫기</Button><Button type="button" disabled={busy} onClick={() => { void register(); }}>{busy ? "등록 중…" : "등록"}</Button></div>
    </Dialog> : null}
    {dialog === "leave" ? <Dialog open title="저장하지 않고 나갈까요?" description="작성한 해석이 저장되지 않았습니다. 나가면 고친 내용이 사라집니다." onClose={() => setDialog(null)}>
      <div className="actions"><Button variant="secondary" type="button" onClick={() => setDialog(null)}>계속 작성</Button><Button variant="danger" type="button" onClick={() => { setSaved(form); navigate(listPath); }}>나가기</Button></div>
    </Dialog> : null}
    {removing ? <Dialog open title="이 사례를 묶음에서 뺄까요?" description="뺀 건은 ‘아직 묶지 않은 건’으로 돌아갑니다." onClose={() => setRemoving(null)}>
      <div className="marketing-dialog-summary"><b>“{removing.text}”</b><span>{removing.title}</span></div>
      <div className="actions"><Button variant="secondary" type="button" onClick={() => setRemoving(null)}>닫기</Button><Button type="button" disabled={busy} onClick={() => { void remove(removing); }}>빼기</Button></div>
    </Dialog> : null}
    <LawOriginalDialog api={api} provisionId={lawId} onClose={() => setLawId(null)} />
  </div>;
}

function MoreCasesDialog({ api, bundle, onClose, onDone }: { api: LibraryApi; bundle: BundleDetail; onClose: () => void; onDone: (bundle: BundleDetail, count: number) => void }) {
  const [cases, setCases] = useState<LibraryCase[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => { api.listCases().then(setCases).catch((cause) => setError(errorText(cause))); }, [api]);
  const put = async () => {
    setSaving(true); setError(null);
    try { onDone(await api.addCases(bundle.bundleId, picked), picked.length); }
    catch (cause) { setError(errorText(cause)); }
    finally { setSaving(false); }
  };
  return <Dialog open title="사례 더 넣기" description={`‘${bundle.name}’ 묶음에 넣을 건을 선택해 주세요.`} onClose={onClose}>
    {cases && cases.length === 0 ? <div className="note">넣을 수 있는 건이 없습니다. 아직 묶지 않은 ‘법무 검토 필요’ 건만 넣을 수 있습니다.</div> : null}
    {cases && cases.length > 0 ? <fieldset className="library-pick"><legend className="sr-only">아직 묶지 않은 건</legend>{cases.map((item) => <label key={item.submissionId} className={picked.includes(item.submissionId) ? "is-checked" : undefined}><input type="checkbox" checked={picked.includes(item.submissionId)} onChange={() => setPicked((ids) => ids.includes(item.submissionId) ? ids.filter((id) => id !== item.submissionId) : [...ids, item.submissionId])} /><span><b>“{item.text}”</b><small>{item.title} · {shortDate(item.sentAt)} 접수</small></span></label>)}</fieldset> : null}
    {!cases && !error ? <p role="status">불러오는 중</p> : null}
    {error ? <p role="alert" className="field__error">{error}</p> : null}
    <div className="actions"><Button variant="secondary" type="button" onClick={onClose}>닫기</Button><Button type="button" disabled={!picked.length || saving} onClick={() => { void put(); }}>{saving ? "넣는 중…" : "넣기"}</Button></div>
  </Dialog>;
}

// ---------- 규칙 상세 ----------

function RuleDetail({ api, bundle, onChange }: { api: LibraryApi; bundle: BundleDetail; onChange: (bundle: BundleDetail) => void }) {
  const navigate = useNavigate();
  const { search } = useLocation();
  const { showToast } = useReviewToast();
  const [confirmOut, setConfirmOut] = useState(false);
  const [saving, setSaving] = useState(false);
  const [lawId, setLawId] = useState<string | null>(null);
  const listPath = withRouteContext("/library/rules", search);
  const events = useMemo(() => bundle.events, [bundle.events]);
  const setTraining = async (inTraining: boolean) => {
    setSaving(true);
    try {
      onChange(await api.setTraining(bundle.bundleId, inTraining));
      setConfirmOut(false);
      showToast("success", inTraining ? "AI 학습 자료에 다시 넣었습니다." : "AI 학습 자료에서 뺐습니다. 규칙은 그대로 남습니다.");
    } catch (cause) { showToast("error", errorText(cause)); }
    finally { setSaving(false); }
  };
  return <div className="page-stack library-bundle">
    <PageHeader back={{ label: "사내 검토 규칙으로", href: listPath, onClick: () => navigate(listPath) }} title={bundle.title}
      actions={bundle.inTraining ? <Button variant="secondary" onClick={() => setConfirmOut(true)}>AI 학습 자료에서 빼기</Button> : <Button variant="secondary" disabled={saving} onClick={() => { void setTraining(true); }}>AI 학습 자료에 다시 넣기</Button>} />
    <p className="library-meta">{bundle.result ? <ResultBadge result={bundle.result} /> : null}<span className="library-badge">{bundle.inTraining ? "AI 학습 자료 포함" : "AI 학습 자료 제외"}</span><span className="inbox-muted">{bundle.registeredBy?.name ?? "–"} · {dotDate(bundle.registeredAt)} 등록</span></p>
    <Card className="library-card">
      <dl className="library-facts">
        <div><dt>해석</dt><dd>{bundle.interpretation}</dd></div>
        <div><dt>이유</dt><dd>{bundle.reason}</dd></div>
        <div><dt>적용 결과</dt><dd>이 표현이 나오면 {bundle.result === "UNSUITABLE" ? "부적합으로 봅니다." : "보완 필요로 알립니다."}</dd></div>
        <div><dt>근거 조문</dt><dd><ul className="library-provisions">{bundle.provisions.map((p) => <li key={p.provisionId}><span><b>{p.docTitle} {p.ref}</b>{p.docKind ? <small className="inbox-muted"> ({lawKindLabel[p.docKind]})</small> : null}{p.text ? <span className="library-provision__text">{p.text}</span> : null}</span><Button variant="secondary" type="button" onClick={() => setLawId(p.provisionId)}>원문 보기</Button></li>)}</ul></dd></div>
      </dl>
    </Card>
    <Card className="library-card"><h2>참고 사례 {bundle.cases.length}건</h2><CaseTable cases={bundle.cases} /></Card>
    <Card className="library-card"><h2>변경 기록</h2>
      <ol className="library-events">{events.map((event, index) => <li key={`${event.occurredAt}-${index}`}><span className="inbox-date">{dotDate(event.occurredAt).slice(5)} {event.occurredAt.slice(11, 16)}</span><span>{event.actor?.name ?? "알 수 없는 사용자"}가 {eventLabel[event.action] ?? event.action}{event.detail && event.action !== "REGISTERED" ? ` (${event.detail})` : ""}.</span></li>)}</ol>
    </Card>
    {confirmOut ? <TrainingOutDialog title={bundle.title} saving={saving} onClose={() => setConfirmOut(false)} onConfirm={() => { void setTraining(false); }} /> : null}
    <LawOriginalDialog api={api} provisionId={lawId} onClose={() => setLawId(null)} />
  </div>;
}
