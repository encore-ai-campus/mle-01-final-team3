import { useCallback, useEffect, useState, type CSSProperties, type FormEvent } from "react";
import { Link, Navigate, useSearchParams } from "react-router-dom";
import { toApiError } from "../api/errors";
import { lawKindLabel, spacedRef, type LawKind, type LawProvision, type LawRow, type LawSearchResult, type LibraryApi } from "../api/libraryApi";
import { LawOriginalDialog } from "../components/domain/LawOriginalDialog";
import { cleanLawText } from "../components/domain/evidenceFormat";
import { PageHeader } from "../components/layout/PageHeader";
import { LibraryCases } from "./LibraryCases";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { Icon } from "../components/ui/Icon";

/** 자료실 (법무만): 법령 원문 검색(LR-1~6) · 사례 모아보기(RC-1~5). 탭은 주소의 ?tab=으로 정한다.
 *  사내 규칙(RR-1~10)은 12/23 사이드바 메뉴(/rules)로 옮겼다. 예전 주소(?tab=rules)는 그리로 보낸다 */
const errorText = (cause: unknown) => toApiError(cause).message;

export function LibraryPage({ api }: { api: LibraryApi }) {
  const [params] = useSearchParams();
  if (params.get("tab") === "rules") return <Navigate to={params.get("rule") ? `/rules?rule=${encodeURIComponent(params.get("rule") ?? "")}` : "/rules"} replace />;
  const tab = tabs.find((item) => item.id === params.get("tab")) ?? tabs[0];
  return <div className="page-stack library-page">
    <PageHeader title="자료실" description={tab.description} />
    <nav className="library-tabs" aria-label="자료실 메뉴">{tabs.map((item) => <Link key={item.id} to={item.id === "laws" ? "/library" : `/library?tab=${item.id}`} aria-current={item === tab ? "page" : undefined}>{item.label}</Link>)}</nav>
    {tab.id === "cases" ? <LibraryCases api={api} /> : <LawSearch api={api} />}
  </div>;
}

const tabs = [
  { id: "laws", label: "법령 원문 검색", description: "현행 법률·시행령·시행규칙·고시 원문을 찾아봅니다." },
  { id: "cases", label: "사례 모아보기", description: "검토 의견을 보낸 보고서가 자동으로 모입니다." },
];

const kinds: { id: LawKind | ""; label: string }[] = [{ id: "", label: "전체" }, ...(Object.keys(lawKindLabel) as LawKind[]).map((id) => ({ id, label: lawKindLabel[id] }))];
const quickWords = ["효과", "체험기", "의약품", "비교"];

function LawSearch({ api }: { api: LibraryApi }) {
  const [query, setQuery] = useState("");
  const [applied, setApplied] = useState("");
  const [kind, setKind] = useState<LawKind | "">("");
  const [openId, setOpenId] = useState<string | null>(null);
  const submit = (event: FormEvent) => { event.preventDefault(); setApplied(query.trim()); };
  // 바로 찾기: 누르면 그 단어로 찾고, 켜진 단어를 다시 누르면 해제해 전체로 돌아간다
  const pick = (word: string) => { const next = applied === word ? "" : word; setQuery(next); setApplied(next); };
  const clear = () => { setQuery(""); setApplied(""); };

  return <Card className="library-card">
    <form className="library-search" onSubmit={submit} role="search">
      <label className="inbox-search library-search__box"><Icon name="search" size={16} /><input aria-label="법령 검색" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="단어나 조문 번호로 검색 (예: 효과, 제5호)" />{query || applied ? <button type="button" className="library-search__clear" aria-label="검색어 지우기" onClick={clear}><Icon name="close" size={16} /></button> : null}</label>
      <Button type="submit">검색</Button>
    </form>
    <div className="library-chips" role="group" aria-label="법령 종류">
      {kinds.map((item) => <button key={item.id || "all"} type="button" className={kind === item.id ? "is-on" : undefined} aria-pressed={kind === item.id} onClick={() => setKind(item.id)}>{item.label}</button>)}
    </div>
    <div className="library-quick"><span className="inbox-muted">바로 찾기</span>{quickWords.map((word) => <button key={word} type="button" className={applied === word ? "is-on" : undefined} aria-pressed={applied === word} onClick={() => pick(word)}>{word}</button>)}</div>
    <SearchResults api={api} q={applied} kind={kind} onOpen={setOpenId} />
    <LawOriginalDialog api={api} provisionId={openId} onClose={() => setOpenId(null)} />
  </Card>;
}

function LoadError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return <div role="alert" className="library-state"><strong>법령 자료를 불러오지 못했습니다.</strong><p>{message}</p><Button variant="secondary" onClick={onRetry}>다시 시도</Button></div>;
}

/** 조문 한 줄씩 (번호 · 조 제목 · 검색어 주변). 검색어가 없으면 조·별표만 보이고 화살표로 펼친다. 본문 전체는 눌러서 원문 팝업에서 본다 */
function SearchResults({ api, q, kind, onOpen }: { api: LibraryApi; q: string; kind: LawKind | ""; onOpen: (provisionId: string) => void }) {
  const [result, setResult] = useState<LawSearchResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [more, setMore] = useState(false);
  const load = useCallback(async () => {
    setResult(null); setError(null);
    try { setResult(await api.searchLaws(q, kind || undefined)); } catch (cause) { setError(errorText(cause)); }
  }, [api, q, kind]);
  useEffect(() => { void load(); }, [load]);
  const loadMore = async () => {
    if (!result) return;
    setMore(true);
    try {
      const next = await api.searchLaws(q, kind || undefined, result.items.length);
      setResult({ items: [...result.items, ...next.items], total: next.total });
    } catch (cause) { setError(errorText(cause)); }
    finally { setMore(false); }
  };
  if (error) return <LoadError message={error} onRetry={() => { void load(); }} />;
  if (!result) return <p role="status" className="inbox-muted">검색 중</p>;
  if (!result.total) return <div className="library-state"><strong>찾는 조문이 없습니다.</strong><p>더 짧은 단어로 검색해 보세요.</p></div>;
  const words = q.split(/\s+/).filter(Boolean);
  return <>
    <p className="library-count" role="status">{q ? <><b>{result.total.toLocaleString()}건</b>을 찾았습니다.</> : <>현행 조·별표 <b>{result.total.toLocaleString()}개</b>입니다. 화살표를 누르면 항·호·목이 펼쳐지고, 단어나 조문 번호로도 검색이 가능합니다.</>}</p>
    <div className="law-results">
      {byDocument(result.items).map((doc) => <section key={doc.key} className="law-doc" aria-label={doc.docTitle}>
        <h3 className="law-doc__head"><span className={`law-kind law-kind--${doc.docKind.toLowerCase()}`}>{lawKindLabel[doc.docKind]}</span>{doc.docTitle}<span className="law-doc__count">{doc.items.length}건</span></h3>
        <ul className="law-lines">
          {doc.items.map((hit) => q
            ? <li key={hit.provisionId}><LawLine line={hit} words={words} onOpen={onOpen} /></li>
            : <ArticleItem key={hit.provisionId} api={api} head={hit} onOpen={onOpen} />)}
        </ul>
      </section>)}
    </div>
    {result.total > result.items.length ? <div className="library-more"><button type="button" className="library-more__button" disabled={more} onClick={() => { void loadMore(); }}>{more ? "불러오는 중…" : `더 보기 (${result.items.length.toLocaleString()}/${result.total.toLocaleString()})`}</button></div> : null}
  </>;
}

/** 조문 한 줄 (번호 · 조 제목 · 본문 앞부분). 누르면 원문 팝업 */
function LawLine({ line, words, onOpen, child = false }: { line: Pick<LawRow, "provisionId" | "ref" | "heading" | "text">; words: string[]; onOpen: (provisionId: string) => void; child?: boolean }) {
  const ref = splitArticle(spacedRef(line.ref));
  const article = !ref.tail && !child;
  const accessibleName = [ref.head || "본문", ref.tail, child ? "" : line.heading, cleanLawText(line.text), "원문 보기"].filter(Boolean).join(" ");
  return <button type="button" aria-label={accessibleName} className={article ? "law-line law-line--article" : "law-line"} onClick={() => onOpen(line.provisionId)}>
    <span className="law-line__ref">{child && ref.tail ? <span className="law-line__tail">{ref.tail}</span> : <><b>{ref.head || "본문"}</b>{ref.tail ? <span className="law-line__tail"> {ref.tail}</span> : null}</>}</span>
    <span className="law-line__heading">{child ? "" : line.heading}</span>
    <span className="law-line__snippet"><Snippet text={cleanLawText(line.text)} words={words} /></span>
    <span className="sr-only">원문 보기</span><span className="law-hit__arrow" aria-hidden="true"><Icon name="chevronRight" size={18} /></span>
  </button>;
}

/** 처음 화면의 조 한 줄. 왼쪽 화살표를 누르면 그 아래 항·호·목이 미끄러지듯 펼쳐진다 (처음 펼칠 때 한 번만 불러온다) */
function ArticleItem({ api, head, onOpen }: { api: LibraryApi; head: LawProvision; onOpen: (provisionId: string) => void }) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<LawRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const count = head.childCount ?? 0;
  const label = splitArticle(spacedRef(head.ref)).head || "본문";
  const fetchRows = async () => {
    setError(null);
    try { setRows(await api.getLawChildren(head.provisionId)); } catch (cause) { setError(errorText(cause)); }
  };
  const toggle = () => {
    setOpen((value) => !value);
    if (!rows && !open) void fetchRows();
  };
  return <li className={open ? "law-article is-open" : "law-article"}>
    <div className="law-article__row">
      {count ? <button type="button" className="law-toggle" aria-expanded={open} aria-label={`${label} 아래 ${count}개 ${open ? "접기" : "펼치기"}`} onClick={toggle}><Icon name="chevronDown" size={16} /></button> : <span className="law-toggle law-toggle--none" aria-hidden="true" />}
      <LawLine line={head} words={[]} onOpen={onOpen} />
    </div>
    {count ? <div className="law-children" aria-hidden={!open} inert={!open}>
      <div className="law-children__inner">
        {error ? <div role="alert" className="law-children__state">{error} <button type="button" className="library-more__button" onClick={() => { void fetchRows(); }}>다시 시도</button></div>
          : !rows ? (open ? <p role="status" className="law-children__state">불러오는 중</p> : null)
            : <ul className="law-lines">{rows.map((row) => <li key={row.provisionId} style={{ "--law-depth": Math.max(0, row.depth - 1) } as CSSProperties}>{/* 들여쓰기는 줄 안쪽 여백으로 (12/24: 바깥 여백은 흰 칸으로 비어 보였다) */}<LawLine line={row} words={[]} onOpen={onOpen} child /></li>)}</ul>}
      </div>
    </div> : null}
  </li>;
}

/** "제3조의4 제2항 제1호" → 조("제3조의4")와 그 아래 꼬리("제2항 제1호"). 조 줄인지(꼬리 없음) 가리는 데도 쓴다 */
function splitArticle(ref: string): { head: string; tail: string } {
  const match = /^(제\d+조(?:의\d+)?|별표\s*\d+(?:의\d+)?)\s*(.*)$/.exec(ref);
  return match ? { head: match[1], tail: match[2] } : { head: ref, tail: "" };
}

/** 본문에서 검색어가 처음 나오는 곳 주변만 보여 주고 검색어를 강조한다 */
function Snippet({ text, words }: { text: string; words: string[] }) {
  const flat = text.replace(/\s+/g, " ");
  const lower = flat.toLowerCase();
  const hit = words.map((word) => ({ word, at: lower.indexOf(word.toLowerCase()) })).filter((item) => item.at >= 0).sort((a, b) => a.at - b.at)[0];
  if (!hit) return <>{flat}</>;
  const start = Math.max(0, hit.at - 20);
  const end = hit.at + hit.word.length;
  return <>{start > 0 ? "…" : ""}{flat.slice(start, hit.at)}<mark>{flat.slice(hit.at, end)}</mark>{flat.slice(end, end + 80)}{end + 80 < flat.length ? "…" : ""}</>;
}

/** 연달아 나오는 같은 법령의 조문을 묶는다 (법령 이름은 머리글에 한 번만) */
function byDocument(items: LawProvision[]) {
  const groups: { key: string; docTitle: string; docKind: LawKind; items: LawProvision[] }[] = [];
  for (const item of items) {
    const last = groups[groups.length - 1];
    if (last && last.items[0].documentId === item.documentId) last.items.push(item);
    else groups.push({ key: `${item.documentId}:${item.provisionId}`, docTitle: item.docTitle, docKind: item.docKind, items: [item] });
  }
  return groups;
}
