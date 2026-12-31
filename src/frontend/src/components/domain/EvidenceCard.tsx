import { useState } from "react";
import type { CheckFinding } from "../../types/domain";
import { prettyLabel } from "../../api/runEvents";
import { violationNames } from "../../api/annex1Rows";
import { EvidencePaths } from "./EvidencePaths";
import { caseFields, casePage, cleanLawText, evidencePlace, hierarchyTrail, isBrokenOcr, joinWrappedLines, recordCaseFields, splitCaseDate } from "./evidenceFormat";
import { RejectedCandidates } from "./RejectedCandidates";
import { Icon } from "../ui/Icon";
import { InfoTip } from "../ui/InfoTip";

/** 검색 색인의 내부 번호 (예: fdb75433e5ba9e14:PG020:S0085). 사람이 읽는 사례 번호가 아니라 숨긴다 */
const INTERNAL_ID = /^[0-9a-f]{12,}:/i;
const CLAMP_AT = 160;

/** 사례 요약을 항목으로 나눈다. 사례집은 "○"로 사례를 구분하고, 끝에 쪽 표시("- 14 -")가 붙어 온다 */
function caseItems(text: string): string[] {
  const cleaned = text.replace(/\s*-\s*\d+\s*-\s*$/, "").trim();
  const parts = cleaned.split(/\s*[○◯●•]\s*/).map((part) => part.trim()).filter(Boolean);
  return parts.length ? parts : [cleaned];
}
const CASE_SHOWN = 3;
/** 광고 문구의 낱말(조사를 뗀 2글자 이상). 사례 목록을 펼칠 때 이 낱말이 많이 들어간 사례를 위로 올린다 */
function queryStems(query: string): string[] {
  const words = query.match(/[가-힣A-Za-z0-9]{2,}/g) ?? [];
  return [...new Set(words.map((word) => word.replace(/(에서|으로|습니다|니다|은|는|이|가|을|를|에|로|와|과|의|도|만|요|다)$/, "")).filter((word) => word.length >= 2))];
}
function byOverlap(items: string[], query: string): string[] {
  const stems = queryStems(query);
  if (!stems.length) return items;
  return items.map((item, index) => ({ item, index, score: stems.filter((stem) => item.includes(stem)).length }))
    .sort((a, b) => b.score - a.score || a.index - b.index).map((row) => row.item);
}
/** 사례집 장 제목 → 위반 유형(표시광고법 제8조 항목 번호). 비방(6)의 긴 제목엔 "비교하는 표현"이 들어 있어 비방을 먼저 본다 */
const HEADING_TYPES: [string, RegExp][] = [["6", /비방/], ["1", /질병/], ["2", /의약품/], ["3", /건강기능식품/], ["5", /기만/], ["4", /거짓|과장/], ["7", /비교/], ["8", /사행|음란/]];
function caseHeading(text: string): string | null {
  const first = caseItems(text)[0] ?? "";
  return /^\d+\.\s/.test(first) ? first : null;
}
/** 지적의 위반 유형과 다른 장의 사례인지. 장 제목이 없거나 유형을 모르면 그대로 둔다
 *  (예: 비방 건에 "5. 소비자를 기만하는 광고" 사례가 붙으면 숨김. 사례집에 비방 사례가 거의 없어 검색이 다른 장을 가져온다, 12/23) */
export function otherTypeCase(summary: string, violationCode: string | null | undefined): boolean {
  const ho = /^(\d+)(?:-|$)/.exec(violationCode ?? "")?.[1];
  const heading = ho ? caseHeading(summary) : null;
  const type = heading ? HEADING_TYPES.find(([, pattern]) => pattern.test(heading))?.[0] : undefined;
  return Boolean(type && type !== ho);
}
type EvidenceItem = CheckFinding["evidence"][number];
/** 근거 위치 한 줄: 소속 계층이 있으면 "시행령 › 별표 1"(문서 이름은 제목에 있어 뺀다), 없으면 원문 위치·쪽 */
function location(item: EvidenceItem): string {
  if (item.documentId === "48310e25251a7f7a" || item.chunkId?.startsWith("48310e25251a7f7a:")) {
    const number = item.sourcePage ?? Number(/:PG(\d+)/.exec(item.chunkId ?? "")?.[1] ?? 0);
    return number ? `자료 순번 ${number} (원문 쪽 아님)` : "원문 쪽 미확인";
  }
  if (item.chunkId && evidencePlace("", item.chunkId)) return evidencePlace("", item.chunkId);
  const trail = item.hierarchy ? hierarchyTrail(item.hierarchy) : [];
  if (trail.length > 1) return trail.slice(trail[0] === item.label ? 1 : 0).join(" › ");
  const ref = prettyLabel(item.source ?? "");
  const span = item.sourceSpan ? prettyLabel(item.sourceSpan) : "";
  return [ref, span && span !== ref ? span : "", item.sourcePage != null && !ref.endsWith("쪽") ? `${item.sourcePage}쪽` : ""].filter(Boolean).join(", ");
}
/** 사례 한 건: 따옴표 속 광고 표현은 굵게, 보도 날짜는 뒤에 작게 */
function CaseLine({ text }: { text: string }) {
  const { body, date } = splitCaseDate(text);
  return <>{body.split(/(‘[^’]+’|'[^']+')/).map((part, index) => index % 2 ? <b key={index}>{part}</b> : part)}{date ? <small className="evidence-case__date"> ({date})</small> : null}</>;
}

/** 사례 요약. 사례집 한 쪽은 사례가 10~20건이라 처음엔 한 줄(소제목 · 사례 N건)로 접어 두고,
 *  펼치면 광고 문구와 낱말이 겹치는 사례부터 보여 준다 (12/23) */
function CaseSummary({ text, query = "" }: { text: string; query?: string }) {
  const [open, setOpen] = useState(false);
  const fields = recordCaseFields(text) ?? caseFields(text);
  if (fields) return <CaseFields fields={fields} />;
  const items = caseItems(text);
  if (items.length === 1 && items[0].length <= CLAMP_AT) return <p className="evidence-case__text">{items[0]}</p>;
  if (items.length === 1) return <p className="evidence-case__text">{open ? items[0] : `${items[0].slice(0, CLAMP_AT).trimEnd()}…`} <MoreButton open={open} onClick={() => setOpen(!open)} label="더보기" /></p>;
  // 첫 항목이 "5. 소비자를 기만하는 표시 또는 광고 [점검 현황]" 같은 소제목이면 따로 뗀다
  const heading = /^\d+\.\s/.test(items[0]) ? items[0].replace(/\s*\[[^\]]*\]\s*$/, "") : null;
  const cases = heading && items.length > 1 ? items.slice(1) : items;
  return <div className="evidence-case__text">
    <button type="button" className="evidence-case__toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
      {heading && cases !== items ? <span className="evidence-case__heading">{heading}</span> : null}
      <span className="evidence-case__count">사례 {cases.length}건</span>
      <Icon name={open ? "chevronUp" : "chevronDown"} size={14} strokeWidth={2} />
    </button>
    {open ? <ul className="evidence-case__items">{byOverlap(cases, query).map((item, index) => <li key={index}><CaseLine text={item} /></li>)}</ul> : null}
  </div>;
}
/** 판단 안내서 사례: "부당 광고 유형 / 광고 매체 / 부당한 광고 문구 / 행정처분"에 이름표를 붙여 보여 준다 */
function CaseFields({ fields }: { fields: NonNullable<ReturnType<typeof caseFields>> }) {
  const [open, setOpen] = useState(false);
  return <dl className="evidence-case__fields">{fields.map((field) => {
    const quotes = open ? field.quotes : field.quotes.slice(0, CASE_SHOWN);
    return <div key={field.label}>
      <dt>{field.label}</dt>
      <dd>
        {field.value}
        {quotes.length ? <ul className="evidence-case__items">{quotes.map((quote, index) => <li key={index}>“{quote}”</li>)}</ul> : null}
        {field.quotes.length > CASE_SHOWN ? <MoreButton open={open} onClick={() => setOpen(!open)} label={`더보기 (${field.quotes.length - CASE_SHOWN}건)`} /> : null}
      </dd>
    </div>;
  })}</dl>;
}
function MoreButton({ open, onClick, label }: { open: boolean; onClick: () => void; label: string }) {
  return <button type="button" className="link-button" aria-expanded={open} onClick={onClick}>{open ? "접기" : label}<Icon name={open ? "chevronUp" : "chevronDown"} size={14} strokeWidth={2} /></button>;
}
/** 이미지 쪽에서 읽은 깨진 글자 (팀 결정 12/14): 글은 보여 주지 않는다. 링크가 있으면 아래 [원문 보기 (45쪽)]만 남고,
 *  링크가 없으면 원문 위치를 안내한다. 사례집 링크는 식약처 게시글이라 쪽 이동(#page)이 안 되어 쪽 번호를 글자로 붙인다 */
function BrokenCase({ url, page }: { url: string | null | undefined; page: string }) {
  if (url) return null;
  return <p className="evidence-case__broken">이미지로 된 쪽이라 원문 PDF{page ? ` ${page}` : ""}에서 확인해 주세요.</p>;
}
type ReferenceCase = NonNullable<CheckFinding["referenceCases"]>[number];
/** 같은 문서의 사례는 한 상자에 모은다 */
function groupCases(cases: ReferenceCase[]): { title: string; items: ReferenceCase[] }[] {
  const groups: { title: string; items: ReferenceCase[] }[] = [];
  for (const item of cases) {
    const group = groups.find((entry) => entry.title === item.title);
    if (group) group.items.push(item); else groups.push({ title: item.title, items: [item] });
  }
  return groups;
}

/** showPaths: 근거 탐색 경로 상자. 법무 화면에서만 켠다 (마케팅은 추론 과정을 볼 필요 없음, 12/15 결정)
 *  onOpenLaw: 근거 법령 이름을 누르면 법령 원문 팝업을 연다 (12/31 마케팅 보고서). 없으면 기존 링크 */
export function EvidenceCard({ finding, showPaths = false, onOpenLaw }: { finding: CheckFinding; showPaths?: boolean; onOpenLaw?: (provisionId: string) => void }) {
  const cases = (finding.referenceCases ?? []).filter((item) => !otherTypeCase(item.summary, finding.violationCode));
  const hiddenAll = cases.length === 0 && (finding.referenceCases?.length ?? 0) > 0;
  return (
    <div className="evidence-card">
      {showPaths ? <EvidencePaths paths={finding.evidencePaths} /> : null}
      <RejectedCandidates audit={finding.candidateAudit} />
      {/* 12/29: 번호만으로는 뜻을 알기 어려워 별표 1 이름을 붙인다 (예: 위반 유형 3 건강기능식품 오인) */}
      {finding.violationCode ? <p className="evidence-card__violation">위반 유형 {finding.violationCode}{violationNames[finding.violationCode] ? <> <b>{violationNames[finding.violationCode]}</b></> : null}</p> : null}
      <div>
        <h3>근거</h3>
        {finding.evidence.length > 0 ? (
          <ul className="evidence-card__items">
            {finding.evidence.map((item) => (
              <li className="evidence-card__item" key={item.evidenceId ?? `${item.label}-${item.source}`}>
                {onOpenLaw && item.chunkId ? <button type="button" className="law-open" title="법령 원문 보기" onClick={() => onOpenLaw(item.chunkId!)}>{item.label}<Icon name="book" size={14} /></button>
                  : item.href ? <a href={item.href} target="_blank" rel="noopener noreferrer">{item.label}</a> : <strong>{item.label}</strong>}
                <ul className="evidence-mini">
                  {location(item) ? <li><b>위치</b><span>{location(item)}</span></li> : null}
                  {item.lawText ? <li className="evidence-mini__law"><b>내용</b><span>{joinWrappedLines(cleanLawText(item.lawText))}</span></li> : null}
                  {item.effectiveDate ? <li><b>시행</b><span>{item.effectiveDate}</span></li> : null}
                  {item.conditions?.includes("유효 여부 미확인") ? <li><b>유효 상태</b><span>유효 여부 미확인</span></li> : null}
                  {item.noticeNo ? <li><b>고시</b><span>{item.noticeNo}</span></li> : null}
                  {item.documentVersion ? <li><b>버전</b><span>{item.documentVersion}</span></li> : null}
                </ul>
              </li>
            ))}
          </ul>
        ) : <p>근거 자료가 없습니다.</p>}
      </div>
      {cases.length > 0 || hiddenAll ? (
        <div>
          {/* 판정 모델은 사례를 고르지 않게 학습돼 있어, Agent가 검색 상위 사례를 붙인다 (12/23). 판정 근거로 오해하지 않게 적는다 */}
          <h3>비슷한 사례<InfoTip text="검색으로 찾은 비슷한 사례로, 판정 근거는 아닙니다" /></h3>
          {hiddenAll ? <p className="evidence-case__empty">같은 위반 유형의 사례가 없습니다.</p> : <ul className="evidence-card__items">
            {groupCases(cases).map((group) => (
              <li className="evidence-card__item" key={group.title}>
                <strong>{group.title}</strong>
                {group.items.map((item) => {
                  const page = item.sourcePage != null ? `${item.sourcePage}쪽` : casePage(item.caseRef);
                  return <div className="evidence-case" key={`${item.caseRef ?? ""}-${item.summary}`}>
                    {group.items.length > 1 && page ? <span className="evidence-case__page">{page}</span> : null}
                    {isBrokenOcr(item.summary) ? <BrokenCase url={item.url} page={page} /> : <CaseSummary text={item.summary} query={finding.phrase} />}
                    {item.caseRef && !INTERNAL_ID.test(item.caseRef) ? <span>사례 번호: {item.caseRef}</span> : null}
                    {item.caseDate ? <span>사례 일자: {item.caseDate}</span> : null}
                    {item.url ? <a href={item.url} target="_blank" rel="noopener noreferrer">원문 보기{page ? ` (${page})` : ""}</a> : null}
                  </div>;
                })}
              </li>
            ))}
          </ul>}
        </div>
      ) : null}
      {/* 대안 문구는 AI 추천을 받았을 때만 채워진다. 비어 있으면 칸을 숨긴다 */}
      {finding.alternatives.length > 0 ? <div>
        <h3>대안 문구</h3>
        <ul>{finding.alternatives.map((alternative) => <li key={alternative}>{alternative}</li>)}</ul>
      </div> : null}
    </div>
  );
}
