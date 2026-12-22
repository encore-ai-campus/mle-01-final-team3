import { useCallback, useEffect, useState, type KeyboardEvent, type ReactNode } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { toApiError } from "../api/errors";
import { ruleCategoryLabel, spacedRef, type LawProvision, type LibraryApi, type RuleCategory, type RuleContent, type RuleDetail, type RuleList, type RuleListItem } from "../api/libraryApi";
import { LawRefLinks } from "../components/domain/LawRefLinks";
import { MarkedText } from "../components/domain/MarkedText";
import { dotDate } from "../components/domain/reportFormat";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable } from "../components/ui/DataTable";
import { Dialog } from "../components/ui/Dialog";
import { Icon } from "../components/ui/Icon";
import { useReviewToast } from "../components/ui/reviewToastContext";

const POLL_MS = 2000; // 초안을 만드는 동안 다시 조회하는 간격
const PHRASES_MAX = 10;
const categoryText = (value: RuleCategory | null) => value ? ruleCategoryLabel[value] : "전체";
const statusText = { PENDING: "검토 대기", IN_REVIEW: "검토 중", OPINION_SENT: "의견 보냄" } as const;

/** 사내 규칙 (시안 RR-1~10). 주소에 rule=이 있으면 상세 */
export function LibraryRules({ api }: { api: LibraryApi }) {
  const [params] = useSearchParams();
  const ruleId = params.get("rule");
  return ruleId ? <RulePage key={ruleId} api={api} ruleId={ruleId} /> : <RuleTable api={api} />;
}

/** 처음엔 '불러오는 중', 그 뒤 다시 조회할 때는 보던 내용을 그대로 두고 바꾼다. waiting이면 끝날 때까지 되풀이해 조회한다 */
function useReloading<T>(fetcher: () => Promise<T>, waiting: (value: T) => boolean) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    const run = () => {
      fetcher().then((value) => {
        if (!active) return;
        setData(value); setError(null);
        if (waiting(value)) timer = window.setTimeout(run, POLL_MS);
      }, (cause: unknown) => { if (active) setError(toApiError(cause).message); });
    };
    run();
    return () => { active = false; window.clearTimeout(timer); };
  }, [fetcher, waiting, revision]);
  return { data, error, reload: useCallback(() => { setError(null); setRevision((value) => value + 1); }, []) };
}

const hasMaking = (list: RuleList) => list.drafts.some((item) => item.status === "MAKING");
const isMaking = (rule: RuleDetail) => rule.status === "MAKING";

function State({ error, onRetry }: { error: string | null; onRetry: () => void }) {
  return error ? <Card className="library-card"><div role="alert" className="library-state"><strong>사내 규칙을 불러오지 못했습니다.</strong><p>{error}</p><Button variant="secondary" onClick={onRetry}>다시 시도</Button></div></Card> : <p role="status" className="inbox-muted">불러오는 중</p>;
}

// ---------- 목록 ----------

function RuleTable({ api }: { api: LibraryApi }) {
  const { showToast } = useReviewToast();
  const fetcher = useCallback(() => api.listRules(), [api]);
  const { data, error, reload } = useReloading(fetcher, hasMaking);
  const [turningOff, setTurningOff] = useState<RuleListItem | null>(null);
  const [pending, setPending] = useState(false);
  const justAdded = (useLocation().state as { justAdded?: string } | null)?.justAdded;
  const act = async (work: () => Promise<unknown>, message?: string) => {
    setPending(true);
    try { await work(); if (message) showToast("success", message); } catch (cause) { showToast("error", toApiError(cause).message); }
    finally { setPending(false); setTurningOff(null); reload(); }
  };
  if (!data) return <State error={error} onRetry={reload} />;
  const off = data.rules.filter((rule) => rule.status === "OFF").length;
  return <>
    {error ? <p role="alert" className="banner banner--bad">최신 상태를 불러오지 못했습니다. {error} <button type="button" className="library-more__button" onClick={reload}>다시 시도</button></p> : null}
    <section className="rule-drafts" aria-label="승인 기다리는 초안">
      <div className="rule-drafts__head"><h2>승인 기다리는 초안</h2><span className="inbox-muted">법무팀은 읽고 [승인]·[고치기]·[버리기] 중 하나만 누르면 됩니다</span></div>
      {data.drafts.length ? data.drafts.map((draft) => <article key={draft.ruleId} className="rule-draft" aria-label={draft.rule ?? `사례 ${draft.caseTitles.length}건의 초안`}>
        <div><p className="rule-draft__title"><span className="rule-ai">AI 초안</span><b>{draft.rule ?? `비슷한 사례 ${draft.caseTitles.length}건의 초안`}</b></p><p className="inbox-muted">사례 {draft.caseTitles.length}건({draft.caseTitles.join(", ")}){draft.lawRefs.length ? ` · 근거 조문 ${draft.lawRefs.join(", ")}` : ""} · {dotDate(draft.createdAt)}</p></div>
        {draft.status === "MAKING" ? <span role="status" className="rule-making"><i aria-hidden="true" />AI가 초안을 만드는 중</span>
          : draft.status === "FAILED" ? <span className="rule-draft__failed"><Icon name="info" size={16} /><span>초안을 만들지 못했습니다</span><Button variant="secondary" disabled={pending} onClick={() => void act(() => api.retryDraft(draft.ruleId))}>다시 만들기</Button></span>
            : <Link className="button" to={`/library?tab=rules&rule=${encodeURIComponent(draft.ruleId)}`} state={{ preview: draft }}>검토하기</Link>}
      </article>) : <p className="rule-drafts__empty">승인 기다리는 초안이 없습니다. 비슷한 사례가 2건 이상 모이면 AI가 초안을 올립니다.</p>}
    </section>
    <Card className="library-card">
      <div><h2>사용 중인 규칙 <span className="inbox-muted">{data.rules.length}개{off ? ` · ${off}개 꺼짐` : ""}</span></h2><p className="inbox-muted">켜진 규칙만 법무 보고서에서 대조합니다. 끄면 다음 심의부터 대조하지 않습니다.</p></div>
      <DataTable rows={data.rules} getRowKey={(rule) => rule.ruleId} isHighlighted={(rule) => rule.ruleId === justAdded} emptyState="아직 사내 규칙이 없습니다." columns={[
        { key: "code", header: "번호", render: (rule) => <Code rule={rule} /> },
        { key: "rule", header: "규칙", render: (rule) => <Link className="rule-name" to={`/library?tab=rules&rule=${encodeURIComponent(rule.ruleId)}`} state={{ preview: rule }}>{rule.rule}{rule.ruleId === justAdded ? <small>방금 등록</small> : null}</Link> },
        { key: "category", header: "분류", render: (rule) => <span className="inbox-muted">{categoryText(rule.productCategory)}</span> },
        { key: "laws", header: "근거 조문", render: (rule) => <LawRefLinks api={api} refs={rule.lawRefs} /> },
        { key: "hits", header: "걸린 횟수", render: (rule) => `${rule.hitCount}회` },
        { key: "date", header: "승인일", render: (rule) => <span className="inbox-date">{dotDate(rule.approvedAt)}</span> },
        { key: "on", header: "사용", render: (rule) => <Toggle rule={rule} disabled={pending} onChange={(on) => { if (on) void act(() => api.setRuleEnabled(rule.ruleId, true), `${rule.code} 규칙을 켰습니다.`); else setTurningOff(rule); }} /> },
      ]} />
    </Card>
    <OffDialog rule={turningOff} hits={turningOff?.hitCount ?? 0} pending={pending} onClose={() => setTurningOff(null)} onConfirm={(rule) => void act(() => api.setRuleEnabled(rule.ruleId, false), `${rule.code} 규칙을 껐습니다.`)} />
  </>;
}

type SomeRule = Pick<RuleListItem, "ruleId" | "code" | "rule" | "status">;
const Code = ({ rule }: { rule: SomeRule }) => <span className={rule.status === "OFF" ? "rule-code rule-code--off" : "rule-code"}>{rule.code}</span>;

function Toggle({ rule, disabled, onChange }: { rule: SomeRule; disabled: boolean; onChange: (on: boolean) => void }) {
  const on = rule.status === "ACTIVE";
  return <button type="button" role="switch" className="rule-toggle" aria-checked={on} aria-label={`${rule.code} 사용`} disabled={disabled} onClick={() => onChange(!on)} />;
}

function OffDialog<T extends SomeRule>({ rule, hits, pending, onClose, onConfirm }: { rule: T | null; hits: number; pending: boolean; onClose: () => void; onConfirm: (rule: T) => void }) {
  return <Dialog open={Boolean(rule)} title={`${rule?.code ?? ""} 규칙을 끌까요?`} description="끄면 다음 법무 보고서부터 이 규칙으로 대조하지 않습니다. 언제든 다시 켤 수 있습니다." onClose={onClose}>
    <p className="ai-report-copybox rule-off">{rule ? <Code rule={rule} /> : null}<span>{rule?.rule} · 걸린 횟수 {hits}회</span></p>
    <div className="actions"><Button variant="secondary" disabled={pending} onClick={onClose}>취소</Button><Button disabled={pending} onClick={() => { if (rule) onConfirm(rule); }}>끄기</Button></div>
  </Dialog>;
}

// ---------- 초안·규칙 상세 ----------

const dropReasons = ["사례끼리 공통점이 아님", "이미 있는 규칙과 겹침", "규칙으로 만들 만큼 중요하지 않음"];

function RulePage({ api, ruleId }: { api: LibraryApi; ruleId: string }) {
  const navigate = useNavigate();
  const { showToast } = useReviewToast();
  const fetcher = useCallback(() => api.getRule(ruleId), [api, ruleId]);
  const { data, error, reload } = useReloading(fetcher, isMaking);
  // 목록에서 누르고 오면 목록에 있던 내용(규칙·조문·표현)을 먼저 그리고, 사례·걸린 보고서는 받아 오는 대로 채운다
  const preview = (useLocation().state as { preview?: RuleListItem } | null)?.preview;
  const rule: RuleDetail | null = data ?? (preview?.ruleId === ruleId && !error ? { ...preview, approvedBy: null, cases: [], hits: { total: preview.hitCount, items: [] } } : null);
  const loading = !data;
  const [editing, setEditing] = useState(false);
  const [dropping, setDropping] = useState(false);
  const [reason, setReason] = useState(dropReasons[0]);
  const [turningOff, setTurningOff] = useState(false);
  const [pending, setPending] = useState(false);
  const back = <Link className="rule-back" to="/library?tab=rules"><Icon name="chevronLeft" size={16} />사내 규칙으로</Link>;
  if (!rule) return <>{back}<State error={error} onRetry={reload} /></>;

  /** 성공하면 done을, 실패하면 이유를 알리고 최신 상태를 다시 읽는다 (고치던 내용은 그대로 둔다) */
  const act = async <T,>(work: () => Promise<T>, done: (value: T) => void) => {
    setPending(true);
    try { done(await work()); } catch (cause) { showToast("error", toApiError(cause).message); reload(); } finally { setPending(false); }
  };
  const isDraft = rule.status === "DRAFT";
  const approve = (content: RuleContent) => void act(() => api.approveRule(ruleId, content), (saved) => { showToast("success", `${saved.code}로 등록했습니다. 다음 법무 보고서부터 대조합니다.`); navigate("/library?tab=rules", { state: { justAdded: saved.ruleId } }); });
  const save = (content: RuleContent) => void act(() => api.editRule(ruleId, content), () => { showToast("success", "규칙을 고쳤습니다."); setEditing(false); reload(); });
  const setEnabled = (on: boolean) => void act(() => api.setRuleEnabled(ruleId, on), () => { setTurningOff(false); reload(); });

  if (rule.status === "MAKING" || rule.status === "FAILED") return <>{back}<Card className="library-card"><div className="library-state">
    {rule.status === "MAKING" ? <span role="status" className="rule-making"><i aria-hidden="true" />AI가 초안을 만드는 중입니다. 다 되면 이 화면에 바로 보입니다.</span>
      : <><strong>초안을 만들지 못했습니다.</strong><p>잠시 후 다시 만들어 주세요. 사례는 그대로 남아 있습니다.</p><Button disabled={pending} onClick={() => void act(() => api.retryDraft(ruleId), reload)}>다시 만들기</Button></>}
  </div></Card></>;

  const content = { rule: rule.rule ?? "", productCategory: rule.productCategory, phrases: rule.phrases, lawRefs: rule.lawRefs };
  const phrases = <span className="rule-tags">{rule.phrases.map((phrase) => <span key={phrase} className="rule-tag">{phrase}</span>)}</span>;
  const made = `사례 ${data ? data.cases.length : preview?.caseTitles.length ?? 0}건`;
  const waiting = <p role="status" className="inbox-muted">불러오는 중</p>;
  return <>
    {back}
    {isDraft || editing ? <section className="rule-sheet" aria-label={isDraft ? "AI 초안" : `${rule.code} 고치기`}>
      <header>{isDraft ? <><span className="rule-ai">AI 초안</span><b>{made}에서 만든 규칙</b><span className="inbox-muted">{dotDate(rule.createdAt)} · GPT로 작성 (제품명과 개인정보는 가린 뒤 외부로 보냄)</span></> : <><Code rule={rule} /><b>규칙 고치기</b></>}</header>
      <div className="rule-sheet__body">
        {editing ? <RuleForm api={api} rule={content} pending={pending} submitLabel={isDraft ? "고친 내용으로 승인" : "저장"} onCancel={() => setEditing(false)} onSubmit={isDraft ? approve : save} /> : <div className="rule-sheet__rule">
          <div><small>규칙</small><h2>{rule.rule}</h2></div>
          <dl><div><dt>적용 분류</dt><dd>{categoryText(rule.productCategory)}</dd></div><div><dt>처리</dt><dd>금지</dd></div><div><dt>근거 조문</dt><dd><LawRefLinks api={api} refs={rule.lawRefs} /></dd></div></dl>
          <div><small>비슷한 표현 (보고서와 대조할 때 씀)</small>{phrases}</div>
        </div>}
        <section aria-label="근거 사례"><small>근거 {made}</small>{loading ? waiting : <ul className="rule-cases">{rule.cases.map((item) => <li key={item.submissionId}><div><b>{item.title}</b><span>{dotDate(item.decidedAt)}</span></div><p>“<MarkedText text={item.adTexts.join(" / ")} marks={rule.phrases} />”</p><p className="rule-cases__opinion">법무: {item.opinion}</p></li>)}</ul>}</section>
      </div>
      {!editing ? <footer><Button variant="secondary" disabled={pending || loading} onClick={() => setDropping(true)}>버리기</Button><Button variant="secondary" disabled={pending || loading} onClick={() => setEditing(true)}>고치기</Button><Button disabled={pending || loading} onClick={() => approve(content)}>승인</Button></footer> : null}
    </section> : <Card className="library-card">
      <div className="rule-page__head">
        <h2><Code rule={rule} />{rule.rule}</h2>
        <div className="rule-page__tools"><span className="inbox-muted">사용</span><Toggle rule={rule} disabled={pending || loading} onChange={(on) => on ? setEnabled(true) : setTurningOff(true)} /><Button variant="secondary" disabled={loading} onClick={() => setEditing(true)}>고치기</Button></div>
      </div>
      <dl className="rule-facts">
        <div><dt>적용 분류</dt><dd>{categoryText(rule.productCategory)}</dd></div>
        <div><dt>근거 조문</dt><dd><LawRefLinks api={api} refs={rule.lawRefs} /></dd></div>
        <div><dt>비슷한 표현</dt><dd>{phrases}</dd></div>
        <div><dt>만든 곳</dt><dd>AI 초안({made}) → {loading ? "" : `${rule.approvedBy?.name ?? "법무 담당자"} `}승인 · {dotDate(rule.approvedAt)}</dd></div>
      </dl>
    </Card>}
    {!isDraft && !editing ? <Card className="library-card"><h2>이 규칙에 걸린 보고서 <span className="inbox-muted">{rule.hits.total}건{!loading && rule.hits.total > rule.hits.items.length ? ` 중 최근 ${rule.hits.items.length}건` : ""}</span></h2>
      {loading ? waiting : <DataTable rows={rule.hits.items} getRowKey={(hit) => hit.submissionId} emptyState="아직 걸린 보고서가 없습니다." columns={[
        { key: "title", header: "보고서", render: (hit) => <Link to={`/legal-submissions/${encodeURIComponent(hit.submissionId)}`}>{hit.title}</Link> },
        { key: "text", header: "걸린 문구", render: (hit) => <span className="case-clip">{hit.matchedTexts.map((text) => `“${text}”`).join(", ")}</span> },
        { key: "sent", header: "법무 보고서 도착일", render: (hit) => <span className="inbox-date">{dotDate(hit.sentAt)}</span> },
        { key: "status", header: "처리 상태", render: (hit) => <span className={`dashboard-pill dashboard-pill--dot dashboard-pill--${hit.legalStatus === "OPINION_SENT" ? "success" : hit.legalStatus === "IN_REVIEW" ? "info" : "muted"}`}>{statusText[hit.legalStatus]}</span> },
      ]} />}</Card> : null}
    <OffDialog rule={turningOff ? rule : null} hits={rule.hits.total} pending={pending} onClose={() => setTurningOff(false)} onConfirm={() => setEnabled(false)} />
    <Dialog open={dropping} title="이 초안을 버릴까요?" description="같은 사례로는 초안을 다시 만들지 않습니다. 사례는 사례 모아보기에 그대로 남습니다." onClose={() => setDropping(false)}>
      <fieldset className="rule-reasons"><legend>버리는 이유 (선택)</legend>{dropReasons.map((item) => <label key={item}><input type="radio" name="drop-reason" checked={reason === item} onChange={() => setReason(item)} />{item}</label>)}</fieldset>
      <div className="actions"><Button variant="secondary" disabled={pending} onClick={() => setDropping(false)}>취소</Button><Button variant="danger" disabled={pending} onClick={() => void act(() => api.dropDraft(ruleId, reason), () => { showToast("success", "초안을 버렸습니다."); navigate("/library?tab=rules"); })}>버리기</Button></div>
    </Dialog>
  </>;
}

function RuleForm({ api, rule, pending, submitLabel, onCancel, onSubmit }: { api: LibraryApi; rule: RuleContent; pending: boolean; submitLabel: string; onCancel: () => void; onSubmit: (content: RuleContent) => void }) {
  const [text, setText] = useState(rule.rule);
  const [category, setCategory] = useState<RuleCategory | "">(rule.productCategory ?? "");
  const [phrases, setPhrases] = useState(rule.phrases);
  const [phrase, setPhrase] = useState("");
  const [lawRefs, setLawRefs] = useState(rule.lawRefs);
  const typed = phrase.trim();
  const usable = typed.replace(/\s/g, "").length >= 2 && !phrases.includes(typed) && phrases.length < PHRASES_MAX;
  const addPhrase = () => { if (usable) { setPhrases([...phrases, typed]); setPhrase(""); } };
  return <div className="rule-form">
    <label className="field">규칙<input value={text} maxLength={200} onChange={(event) => setText(event.target.value)} /></label>
    <div className="rule-form__pair">
      <label className="field">적용 분류<select value={category} onChange={(event) => setCategory(event.target.value as RuleCategory | "")}><option value="">전체</option>{Object.entries(ruleCategoryLabel).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
      <div role="group" aria-label="근거 조문" className="rule-taglist"><b>근거 조문</b>
        <LawPicker api={api} onPick={(ref) => setLawRefs((current) => current.includes(ref) || current.length >= 10 ? current : [...current, ref])} />
        <Tags items={lawRefs} onRemove={(item) => setLawRefs(lawRefs.filter((value) => value !== item))} />
        <p className="inbox-muted">자료실 법령 검색으로 고릅니다.</p>
      </div>
    </div>
    <div role="group" aria-label="비슷한 표현" className="rule-taglist"><b>비슷한 표현 (보고서와 대조할 때 씀)</b>
      <Tags items={phrases} onRemove={(item) => setPhrases(phrases.filter((value) => value !== item))}><input className="rule-form__phrase" aria-label="표현 추가" value={phrase} maxLength={30} placeholder="표현 추가 후 Enter" onChange={(event) => setPhrase(event.target.value)} onKeyDown={onEnter(addPhrase)} /></Tags>
    </div>
    <div className="actions"><Button variant="secondary" disabled={pending} onClick={onCancel}>취소</Button><Button disabled={pending || !text.trim() || !phrases.length} onClick={() => onSubmit({ rule: text.trim(), productCategory: category || null, phrases, lawRefs })}>{submitLabel}</Button></div>
  </div>;
}

/** Enter로 더하기. 한글을 조합하는 중의 Enter는 무시한다 (글자가 두 번 들어가지 않게) */
const onEnter = (work: () => void) => (event: KeyboardEvent) => { if (event.key === "Enter" && !event.nativeEvent.isComposing) { event.preventDefault(); work(); } };

function Tags({ items, onRemove, children }: { items: string[]; onRemove: (item: string) => void; children?: ReactNode }) {
  return <div className="rule-tags">{items.map((item) => <span key={item} className="rule-tag">{item}<button type="button" aria-label={`${item} 빼기`} onClick={() => onRemove(item)}><Icon name="close" size={14} /></button></span>)}{children}</div>;
}

function LawPicker({ api, onPick }: { api: LibraryApi; onPick: (ref: string) => void }) {
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<LawProvision[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const search = () => { if (query.trim()) { setError(null); api.searchLaws(query.trim()).then((value) => setFound(value.items), (cause: unknown) => setError(toApiError(cause).message)); } };
  return <>
    <label className="inbox-search rule-form__law"><Icon name="search" size={16} /><input aria-label="근거 조문 검색" value={query} placeholder="조문 검색 후 Enter (예: 제8조 효능)" onChange={(event) => setQuery(event.target.value)} onKeyDown={onEnter(search)} /></label>
    {error ? <p role="alert" className="field__error">{error}</p> : found ? found.length ? <ul className="rule-laws">{found.map((law) => <li key={law.provisionId}><button type="button" onClick={() => { onPick(`${law.docTitle} ${spacedRef(law.ref)}`.trim()); setFound(null); setQuery(""); }}><b>{law.docTitle} {spacedRef(law.ref)}</b><span>{law.text}</span></button></li>)}</ul> : <p role="status" className="inbox-muted">찾는 조문이 없습니다.</p> : null}
  </>;
}
