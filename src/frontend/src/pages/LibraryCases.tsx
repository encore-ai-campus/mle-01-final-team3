import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { toApiError } from "../api/errors";
import { ruleCategoryLabel, type CaseList, type CaseListItem, type CaseQuery, type LibraryApi, type RuleCategory } from "../api/libraryApi";
import { MarkedText } from "../components/domain/MarkedText";
import { dotDate } from "../components/domain/reportFormat";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable } from "../components/ui/DataTable";
import { Dialog } from "../components/ui/Dialog";
import { Icon } from "../components/ui/Icon";
import { useReviewToast } from "../components/ui/reviewToastContext";

/** 사례 모아보기 (시안 RC-1~5): 법무가 의견을 보낸 보고서. 규칙 초안은 비슷한 사례가 모이면 백엔드가 자동으로 만든다 */
export function LibraryCases({ api }: { api: LibraryApi }) {
  const [text, setText] = useState("");
  const [query, setQuery] = useState<CaseQuery>({ days: 30 });
  const [result, setResult] = useState<CaseList | null>(null);
  const [empty, setEmpty] = useState(false); // 조건과 상관없이 사례가 하나도 없음
  const [error, setError] = useState<string | null>(null);
  const [more, setMore] = useState(false);
  const [opened, setOpened] = useState<CaseListItem | null>(null);
  const [revision, setRevision] = useState(0);
  const { showToast } = useReviewToast();

  useEffect(() => {
    let active = true;
    setResult(null); setError(null);
    const load = async () => {
      const value = await api.listCases(query);
      // 처음 조건(최근 30일)에 맞는 게 없을 뿐인지, 사례가 아예 없는지 가린다
      const none = !value.total && !(await api.listCases({})).total;
      if (active) { setEmpty(none); setResult(value); }
    };
    load().catch((cause: unknown) => { if (active) setError(toApiError(cause).message); });
    return () => { active = false; };
  }, [api, query, revision]);

  const change = (values: Partial<CaseQuery>) => setQuery((current) => ({ ...current, ...values }));
  const submit = (event: FormEvent) => { event.preventDefault(); change({ q: text.trim() || undefined }); };
  const loadMore = async () => {
    if (!result) return;
    setMore(true);
    try {
      const next = await api.listCases(query, result.items.length);
      setResult((current) => current === result ? { items: [...result.items, ...next.items], total: next.total || result.total } : current);
    } catch (cause) { showToast("error", toApiError(cause).message); } finally { setMore(false); }
  };

  return <>
    <form className="inbox-toolbar case-filters" onSubmit={submit} role="search">
      <label className="inbox-search"><Icon name="search" size={16} /><input aria-label="사례 검색" value={text} onChange={(event) => setText(event.target.value)} placeholder="제품명, 문구, 의견으로 찾기" /></label>
      <select aria-label="분류" value={query.category ?? ""} onChange={(event) => change({ category: (event.target.value || undefined) as RuleCategory | undefined })}><option value="">분류: 전체</option>{Object.entries(ruleCategoryLabel).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
      <select aria-label="사내 규칙" value={query.linked ?? ""} onChange={(event) => change({ linked: (event.target.value || undefined) as CaseQuery["linked"] })}><option value="">사내 규칙: 전체</option><option value="NONE">사내 규칙: 규칙 없음</option><option value="LINKED">사내 규칙: 규칙 있음</option></select>
      <select aria-label="의견 전송일" value={query.days ?? ""} onChange={(event) => change({ days: Number(event.target.value) || undefined })}><option value="">의견 전송일: 전체</option><option value="7">의견 전송일: 최근 7일</option><option value="30">의견 전송일: 최근 30일</option><option value="90">의견 전송일: 최근 90일</option></select>
    </form>
    {error ? <Card className="library-card"><div role="alert" className="library-state"><strong>사례를 불러오지 못했습니다</strong><p>잠시 후 다시 시도해 주세요.</p><Button variant="secondary" onClick={() => setRevision((value) => value + 1)}>다시 시도</Button></div></Card>
      : !result ? <p role="status" className="inbox-muted">불러오는 중</p>
        : empty ? <Card className="library-card"><div className="library-state"><strong>아직 모인 사례가 없습니다</strong><p>검토함에서 의견을 보내면 이곳에 자동으로 모입니다.</p><Link className="button button--secondary" to="/legal-submissions">검토함으로 가기</Link></div></Card>
          : <>
            {query.linked !== "NONE" ? <p className="note"><Icon name="info" size={16} /><span>비슷한 문구의 사례가 2건 이상 모이면 AI가 <b>사내 규칙</b> 탭에 규칙 초안을 올립니다. 법무팀이 승인해야 규칙이 됩니다.</span></p> : null}
            <Card className="library-card"><div className="case-table"><DataTable rows={result.items} getRowKey={(item) => item.submissionId} emptyState="조건에 맞는 사례가 없습니다." columns={[
              { key: "title", header: "보고서", render: (item) => <button type="button" className="case-title" onClick={() => setOpened(item)}><b>{item.title}</b><span>{ruleCategoryLabel[item.productCategory]}</span></button> },
              { key: "decision", header: "AI 판정", render: (item) => <Decision item={item} /> },
              { key: "text", header: "AI가 짚은 문구", render: (item) => <span className="case-clip">“{item.adTexts.join(" / ")}”</span> },
              { key: "opinion", header: "법무 의견", render: (item) => <span className="case-clip case-clip--wide">{item.opinion}</span> },
              { key: "rules", header: "사내 규칙", render: (item) => <RuleLinks rules={item.rules} /> },
              { key: "date", header: "의견 전송일", render: (item) => <span className="inbox-date">{dotDate(item.decidedAt)}</span> },
            ]} /></div>
              {result.total > result.items.length ? <div className="library-more"><button type="button" className="library-more__button" disabled={more} onClick={() => void loadMore()}>{more ? "불러오는 중…" : `더 보기 (${result.items.length}/${result.total})`}</button></div> : null}
            </Card>
            <p className="inbox-muted case-count" role="status">{query.linked === "NONE" ? `${result.total.toLocaleString()}건 · 법무 의견이 ‘문제없음’인 사례는 규칙 초안에 쓰이지 않습니다.` : `전체 ${result.total.toLocaleString()}건 · 최근 의견 순`}</p>
          </>}
    {opened ? <CaseDrawer item={opened} onClose={() => setOpened(null)} /> : null}
  </>;
}

const Decision = ({ item }: { item: CaseListItem }) => <span className={`dashboard-pill dashboard-pill--dot dashboard-pill--${item.decision === "SUITABLE" ? "success" : "danger"}`}>{item.decision === "SUITABLE" ? "적합" : "부적합"}</span>;
const ruleHref = (ruleId: string) => `/library?tab=rules&rule=${encodeURIComponent(ruleId)}`;

function RuleLinks({ rules }: { rules: CaseListItem["rules"] }) {
  if (!rules.length) return <span className="inbox-muted">–</span>;
  return <span className="rule-codes">{rules.map((rule) => <RuleLink key={rule.ruleId} rule={rule} />)}</span>;
}

function RuleLink({ rule }: { rule: CaseListItem["rules"][number] }) {
  return <Link to={ruleHref(rule.ruleId)} className={rule.code ? rule.status === "OFF" ? "rule-code rule-code--off" : "rule-code" : "rule-wait"}>{rule.code ?? (rule.status === "MAKING" ? "초안 만드는 중" : "초안 승인 대기")}</Link>;
}

function CaseDrawer({ item, onClose }: { item: CaseListItem; onClose: () => void }) {
  return <Dialog open size="side" title={item.title} onClose={onClose}>
    <div className="case-drawer">
      <p className="case-drawer__tags"><span className="rule-tag">{ruleCategoryLabel[item.productCategory]}</span><Decision item={item} /></p>
      <section><h3>검토한 광고 문구</h3><p className="ai-report-copybox report-copy"><MarkedText text={item.reviewedText} marks={item.adTexts.filter((text) => text !== item.reviewedText)} /></p></section>
      <section><h3>법무 의견 <span className="inbox-muted">· {[item.reviewer?.name, dotDate(item.decidedAt)].filter(Boolean).join(" · ")}</span></h3><p className="report-copy">{item.opinion}</p></section>
      <section><h3>연결된 사내 규칙</h3>{item.rules.length ? item.rules.map((rule) => <p key={rule.ruleId} className="case-drawer__rule"><RuleLink rule={rule} />{rule.rule ? <span>{rule.rule}</span> : null}<Link to={ruleHref(rule.ruleId)}>{rule.code ? "규칙 보기" : "초안 보기"}</Link></p>) : <p className="inbox-muted">없음</p>}</section>
      <Link className="button button--secondary" to={`/legal-submissions/${encodeURIComponent(item.submissionId)}`}>보고서 전체 열기</Link>
    </div>
  </Dialog>;
}
