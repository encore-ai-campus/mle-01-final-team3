import { useCallback, useEffect, useState, type FormEvent } from "react";
import { toApiError } from "../api/errors";
import { lawKindLabel, type LawKind, type LawSearchResult, type LibraryApi } from "../api/libraryApi";
import { LawOriginalDialog } from "../components/domain/LawOriginalDialog";
import { PageHeader } from "../components/layout/PageHeader";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { Icon } from "../components/ui/Icon";

/** 자료실 (법무만, 시안 LR-1~6): 법령 원문 검색. 사례 모아보기·사내 검토 규칙은 범위를 다시 정한 뒤 붙인다. */
const errorText = (cause: unknown) => toApiError(cause).message;

export function LibraryPage({ api }: { api: LibraryApi }) {
  return <div className="page-stack library-page">
    <PageHeader title="자료실" description="현행 법률·시행령·시행규칙·고시 원문을 찾아봅니다." />
    <LawSearch api={api} />
  </div>;
}

const kinds: { id: LawKind | ""; label: string }[] = [{ id: "", label: "전체" }, ...(Object.keys(lawKindLabel) as LawKind[]).map((id) => ({ id, label: lawKindLabel[id] }))];
const quickWords = ["효과", "체험기", "의약품", "비교", "제5호"];

function LawSearch({ api }: { api: LibraryApi }) {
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
              <span className="law-hit__head"><b>{hit.ref || hit.docTitle}</b>{hit.heading ? <span className="library-badge">{hit.heading}</span> : null}</span>
              <span className="law-hit__text">{hit.text}</span>
              <span className="law-hit__doc"><span className="inbox-muted">{lawKindLabel[hit.docKind]} · {hit.docTitle}</span><span className="law-hit__open">원문 보기</span></span>
            </button>
          </li>)}
        </ul>
      </> : null}
    {!applied && !error ? <div className="library-state"><strong>찾을 단어나 조문 번호를 입력해 주세요.</strong><p>현행 법률·시행령·시행규칙·고시 원문에서 찾습니다.</p></div> : null}
    <LawOriginalDialog api={api} provisionId={openId} onClose={() => setOpenId(null)} />
  </Card>;
}
