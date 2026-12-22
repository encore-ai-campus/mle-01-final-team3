import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toApiError } from "../../api/errors";
import type { LibraryApi, RuleDetail } from "../../api/libraryApi";
import type { RuleCheck, RuleCheckResult } from "../../api/reviewFlowTypes";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { LawRefLinks } from "./LawRefLinks";
import { MarkedText } from "./MarkedText";
import { dotDate } from "./reportFormat";

/** 법무 보고서의 '사내 규칙 확인' (시안 RP-1~7). 걸린 규칙은 자세히, 안 걸린 규칙도 '해당 없음'으로 보인다. AI 판정은 바꾸지 않는다 */
export function RuleCheckBox({ check, api, submissionId, onWrite, onRecheck }: { check: RuleCheck | null; api: LibraryApi; /** 지금 보는 건. 이전 사례에서 뺀다 */ submissionId: string; /** 의견을 쓸 수 있는 담당자일 때만 */ onWrite?: (result: RuleCheckResult) => void; onRecheck: () => Promise<void> }) {
  const [pending, setPending] = useState(false);
  const recheck = async () => { setPending(true); try { await onRecheck(); } finally { setPending(false); } };
  const hits = check?.results.filter((result) => result.hit) ?? [];
  const misses = check?.results.filter((result) => !result.hit) ?? [];
  const done = check?.status === "DONE";
  const summary = !done ? "" : !check.results.length ? "사용 중인 사내 규칙이 없습니다" : `켜진 규칙 ${check.results.length}개와 대조 · ${hits.length ? `${hits.length}개 걸림` : "걸린 규칙 없음"}`;
  return <section className="rule-box" aria-label="사내 규칙 확인">
    <header className="rule-box__head"><h3>사내 규칙 확인</h3><span>{summary}</span>{done && !check.results.length ? <Link to="/library?tab=rules">자료실에서 보기</Link> : null}</header>
    {!done ? <div className="rule-box__body rule-box__state"><p>{check ? "사내 규칙과 대조하지 못했습니다. AI 판정에는 영향이 없습니다." : "아직 사내 규칙과 대조하지 않은 보고서입니다."}</p><Button variant="secondary" disabled={pending} onClick={() => void recheck()}>{pending ? "확인 중…" : check ? "다시 확인" : "지금 확인"}</Button></div> : null}
    {done && check.results.length ? <div className="rule-box__body">
      {hits.map((result) => <article key={result.ruleId} className="rule-hit" aria-label={`${result.code} 걸림`}>
        <h4><span className="rule-code">{result.code}</span>{result.rule}</h4>
        <dl className="rule-facts">
          <div><dt>걸린 문구</dt><dd>{result.matches.map((match) => <span key={match.phrase} className="rule-hit__match">“{match.text}” <small>← 규칙의 비슷한 표현 “{match.phrase}”</small></span>)}</dd></div>
          <div><dt>근거 조문</dt><dd><LawRefLinks api={api} refs={result.lawRefs} /></dd></div>
          <PastCases api={api} rule={result} submissionId={submissionId} />
        </dl>
        {onWrite ? <div className="rule-hit__actions"><Button onClick={() => onWrite(result)}>이 규칙으로 의견 쓰기</Button></div> : null}
      </article>)}
      {misses.length ? <ul className="rule-misses">{misses.map((result) => <li key={result.ruleId}><span className="rule-code rule-code--off">{result.code}</span><span>{result.rule}</span><span className="rule-misses__ok"><Icon name="check" size={16} />해당 없음</span></li>)}</ul> : null}
    </div> : null}
  </section>;
}

/** 이전 사례 줄과 [사례 보기] 창: 규칙을 만든 사례와, 그 뒤 같은 규칙에 걸려 의견을 보낸 보고서 */
function PastCases({ api, rule, submissionId }: { api: LibraryApi; rule: RuleCheckResult; submissionId: string }) {
  const [cases, setCases] = useState<ReturnType<typeof pastCases> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    let active = true;
    api.getRule(rule.ruleId).then((value) => { if (active) setCases(pastCases(value).filter((item) => item.id !== submissionId)); }, (cause: unknown) => { if (active) setError(toApiError(cause).message); });
    return () => { active = false; };
  }, [api, rule.ruleId, submissionId]);
  return <div><dt>이전 사례</dt><dd>
    {error ? `불러오지 못했습니다. ${error}` : !cases ? "불러오는 중" : <>같은 규칙으로 의견 {cases.length}건 {cases.length ? <button type="button" className="law-ref" aria-label={`${rule.code} 사례 보기`} onClick={() => setOpen(true)}>사례 보기</button> : null}</>}
    <Dialog open={open} size="wide" title={`${rule.code} 이전 사례 ${cases?.length ?? 0}건`} description="같은 규칙으로 법무팀이 보낸 의견입니다." onClose={() => setOpen(false)}>
      <ul className="rule-cases">{cases?.map((item) => <li key={item.id}><div><b>{item.title}</b><span>{dotDate(item.date)}</span></div><p>“<MarkedText text={item.text} marks={[item.text]} />”</p><p className="rule-cases__opinion">법무: {item.opinion}</p></li>)}</ul>
      <div className="actions"><Button variant="secondary" onClick={() => setOpen(false)}>닫기</Button></div>
    </Dialog>
  </dd></div>;
}

function pastCases(detail: RuleDetail) {
  const all = [
    ...detail.cases.map((item) => ({ id: item.submissionId, title: item.title, date: item.decidedAt, text: item.adTexts.join(" / "), opinion: item.opinion })),
    ...detail.hits.items.filter((item) => item.opinion).map((item) => ({ id: item.submissionId, title: item.title, date: item.decidedAt, text: item.matchedTexts.join(", "), opinion: item.opinion })),
  ];
  return [...new Map(all.map((item) => [item.id, item])).values()].sort((a, b) => (b.date ?? "").localeCompare(a.date ?? ""));
}
