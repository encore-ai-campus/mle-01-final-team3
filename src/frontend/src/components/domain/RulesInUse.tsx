import { useEffect, useState } from "react";
import { Icon } from "../ui/Icon";
import { toApiError } from "../../api/errors";
import { ruleCategoryLabel, type LibraryApi, type RuleInUse } from "../../api/libraryApi";

/** 식품표시광고법 제8조 제1항 각 호 → 마케팅이 읽을 이유 (12/23: 조문 번호만으로는 뭘 조심하라는지 모호하다는 의견) */
const HO_REASON: Record<string, string> = {
  "1": "질병을 예방·치료하는 효능이 있는 것으로 인식될 수 있음",
  "2": "의약품으로 오인될 수 있음",
  "3": "건강기능식품으로 오인될 수 있음",
  "4": "거짓·과장 광고가 될 수 있음",
  "5": "소비자를 속이는 광고가 될 수 있음",
  "6": "다른 업체나 그 제품을 깎아내리는 광고가 될 수 있음",
  "7": "부당하게 비교하는 광고가 될 수 있음",
  "8": "사행심을 부추기거나 음란한 광고가 될 수 있음",
  "9": "다른 회사 제품으로 오인·혼동될 수 있음",
  "10": "심의를 받지 않은 광고가 될 수 있음",
};
const LAW8_HO = /표시\s*[ㆍ·]\s*광고에\s*관한\s*법률\s*제8조\s*제1항\s*제(\d+)호/;
/** 조문 하나 → { 이유, 조문 줄임 }. 제8조 제1항 N호가 아니면 이유 없이 조문만 */
export function lawReason(ref: string): { reason: string | null; ref: string } {
  const ho = LAW8_HO.exec(ref)?.[1];
  const short = ref.replace(/식품\s*등의\s*표시\s*[ㆍ·]\s*광고에\s*관한\s*법률/, "식품표시광고법");
  return { reason: ho ? HO_REASON[ho] ?? null : null, ref: short };
}

/** 규칙 한 줄 (번호 · 규칙 · 대상). 누르면 피할 표현·근거 조문이 펼쳐진다.
 *  이유(reason)는 "두 사례 모두 …"처럼 법무가 본 사례 이야기라 마케팅에는 보여 주지 않는다 */
function RuleRow({ rule }: { rule: RuleInUse }) {
  const [open, setOpen] = useState(false);
  return <li className={open ? "is-open" : undefined}>
    <button type="button" className="rules-in-use__row" aria-expanded={open} onClick={() => setOpen(!open)}>
      {/* 조각 사이 공백: jsdom 31처럼 글자를 붙여 읽는 곳에서도 버튼 이름이 "R-1 규칙 대상"이 되게 (flex라 화면엔 영향 없음) */}
      <span className="rule-code">{rule.code}</span>{" "}
      <span className="rules-in-use__rule">{rule.rule}</span>{" "}
      <span className="rules-in-use__target">{rule.productCategory ? ruleCategoryLabel[rule.productCategory] : "전체 제품"}</span>
      <Icon name={open ? "chevronUp" : "chevronDown"} size={16} />
    </button>
    {open ? <dl>
      {rule.phrases.length ? <div><dt>피할 표현</dt><dd className="rules-in-use__phrases">{rule.phrases.map((phrase) => <span key={phrase}>{phrase}</span>)}</dd></div> : null}
      {rule.lawRefs.length ? <div><dt>이유</dt><dd><ul className="rules-in-use__reasons">{rule.lawRefs.map((ref) => {
        const { reason, ref: short } = lawReason(ref);
        return <li key={ref}>{reason ? <>{reason} <small>({short})</small></> : short}</li>;
      })}</ul></dd></div> : null}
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
      <p>법무팀이 승인한 규칙입니다. 광고 문구 작성 시 함께 확인합니다.</p>
    </header> : null}
    {error ? <div role="alert" className="rules-in-use__state"><p>사내 규칙을 불러오지 못했습니다. {error}</p><button type="button" className="link-button" onClick={() => setRevision((value) => value + 1)}>다시 시도</button></div>
      // 12/24: 불러오는 중에도 빈 상자와 같은 자리에, 검토함처럼 반짝이는 막대로 (글은 화면 낭독기용)
      : !rules ? <div role="status" className={`rules-in-use__loading ${variant === "page" ? "card" : "rules-in-use__empty-box"}`}><span className="skeleton" aria-hidden="true" /><span className="skeleton" aria-hidden="true" /><span className="skeleton skeleton--short" aria-hidden="true" /><span className="sr-only">불러오는 중</span></div>
        : !rules.length ? variant === "page"
          // 사이드바 화면에서는 검토함 빈 화면처럼 상자 안에 보인다 (12/24)
          ? <div className="card report-empty rules-in-use__empty"><strong>아직 승인된 사내 규칙이 없습니다.</strong><p>법무팀이 규칙을 승인하면 이곳에 표시됩니다.</p></div>
          : <p className="rules-in-use__empty-box">아직 승인된 사내 규칙이 없습니다.</p>
          : <ul className="rules-in-use__list">{rules.map((rule) => <RuleRow key={rule.ruleId} rule={rule} />)}</ul>}
  </section>;
}
