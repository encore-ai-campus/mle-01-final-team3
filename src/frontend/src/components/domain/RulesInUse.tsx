import { useEffect, useState } from "react";
import { Icon } from "../ui/Icon";
import { toApiError } from "../../api/errors";
import { ruleCategoryLabel, type LibraryApi, type RuleInUse } from "../../api/libraryApi";

/** 규칙 한 줄 (번호 · 규칙 · 대상). 누르면 피할 표현·근거 조문이 펼쳐진다.
 *  이유(reason)는 "두 사례 모두 …"처럼 법무가 본 사례 이야기라 마케팅에는 보여 주지 않는다 */
function RuleRow({ rule }: { rule: RuleInUse }) {
  const [open, setOpen] = useState(false);
  return <li className={open ? "is-open" : undefined}>
    <button type="button" className="rules-in-use__row" aria-expanded={open} onClick={() => setOpen(!open)}>
      <span className="rule-code">{rule.code}</span>
      <span className="rules-in-use__rule">{rule.rule}</span>
      <span className="rules-in-use__target">{rule.productCategory ? ruleCategoryLabel[rule.productCategory] : "전체 제품"}</span>
      <Icon name={open ? "chevronUp" : "chevronDown"} size={16} />
    </button>
    {open ? <dl>
      {rule.phrases.length ? <div><dt>피할 표현</dt><dd className="rules-in-use__phrases">{rule.phrases.map((phrase) => <span key={phrase}>{phrase}</span>)}</dd></div> : null}
      {rule.lawRefs.length ? <div><dt>근거 조문</dt><dd>{rule.lawRefs.join(", ")}</dd></div> : null}
    </dl> : null}
  </li>;
}

/** 법무팀이 승인해 쓰고 있는 사내 규칙 (마케팅도 봄, 12/23 팀 결정). 읽기 전용.
 *  panel: 마케팅 보고서 오른쪽 칸. page: 마케팅 사이드바 '사내 규칙' 화면 */
export function RulesInUse({ api, variant = "panel" }: { api: LibraryApi; variant?: "panel" | "page" }) {
  const [rules, setRules] = useState<RuleInUse[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    setError(null);
    api.listRulesInUse().then((value) => { if (active) setRules(value); }, (cause: unknown) => { if (active) setError(toApiError(cause).message); });
    return () => { active = false; };
  }, [api, revision]);
  const Heading = "h3";
  return <section className={`rules-in-use rules-in-use--${variant}`} aria-label="사내 규칙">
    {variant === "panel" ? <header className="rules-in-use__head">
      <Heading>사내 규칙</Heading>
      <p>법무팀이 승인한 규칙입니다. 광고 문구를 쓸 때 함께 확인해 주세요.</p>
    </header> : null}
    {error ? <div role="alert" className="rules-in-use__state"><p>사내 규칙을 불러오지 못했습니다. {error}</p><button type="button" className="link-button" onClick={() => setRevision((value) => value + 1)}>다시 시도</button></div>
      : !rules ? <p role="status" className="rules-in-use__state">불러오는 중</p>
        : !rules.length ? <p className="rules-in-use__state">아직 승인된 사내 규칙이 없습니다.</p>
          : <ul className="rules-in-use__list">{rules.map((rule) => <RuleRow key={rule.ruleId} rule={rule} />)}</ul>}
  </section>;
}
