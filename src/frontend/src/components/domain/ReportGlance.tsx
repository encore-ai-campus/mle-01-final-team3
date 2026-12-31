import { violationNames } from "../../api/annex1Rows";
import type { CheckFinding } from "../../types/domain";
import { Icon } from "../ui/Icon";
import { otherTypeCase } from "./EvidenceCard";
import { evidencePlace } from "./evidenceFormat";

/** 마케팅 부적합 보고서의 '한눈에 보기' (12/31 B안).
 *  검토 요약이 판단 근거 글과 똑같아서 문장 대신 항목으로 보여 준다. 판정은 머리글에 있어 뺀다.
 *  걸린 표현은 이 칸이 아니라 광고 문구에 칠한다. 근거 법령은 이름을 누르면 원문 팝업, 사례는 원문 링크 */
export function ReportGlance({ findings, legalCheckMessages, onOpenLaw }: { findings: CheckFinding[]; /** 법무 검토가 필요한 이유 (없으면 '필요 없음') */ legalCheckMessages: string[]; onOpenLaw?: (provisionId: string) => void }) {
  const codes = [...new Set(findings.map((finding) => finding.violationCode).filter((code): code is string => Boolean(code)))];
  const laws = unique(findings.flatMap((finding) => finding.evidence.map((item) => ({ key: item.chunkId ?? `${item.label}-${item.source}`, name: `「${item.label}」 ${evidencePlace(item.source ?? "", item.chunkId)}`.trim(), chunkId: item.chunkId }))));
  // 보고서 근거 칸과 같은 사례만 (다른 위반 유형 장의 사례는 숨긴다)
  const cases = unique(findings.flatMap((finding) => (finding.referenceCases ?? []).filter((item) => !otherTypeCase(item.summary, finding.violationCode))
    .map((item) => ({ key: item.title, name: item.title, href: item.url ?? null }))));
  return <dl className="report-glance">
    {codes.length ? <><dt>위반 유형</dt><dd>{codes.map((code) => <span key={code} className="report-glance__line">위반 유형 {code}{violationNames[code] ? <b> {violationNames[code]}</b> : null}</span>)}</dd></> : null}
    {laws.length ? <><dt>근거 법령</dt><dd>{laws.map((law) => <span key={law.key} className="report-glance__line">
      {onOpenLaw && law.chunkId ? <button type="button" className="law-open" title="법령 원문 보기" onClick={() => onOpenLaw(law.chunkId!)}>{law.name}<Icon name="book" size={14} /></button>
        : law.name /* 기존 법령 링크(url)는 그 조항으로 가지 않아 쓰지 않는다 (12/31 사용자 확인) */}
    </span>)}</dd></> : null}
    {cases.length ? <><dt>비슷한 사례</dt><dd>{cases.map((item) => <span key={item.key} className="report-glance__line">
      {item.href ? <a href={item.href} target="_blank" rel="noopener noreferrer">{item.name}</a> : item.name}
    </span>)}<span className="report-glance__note">검색으로 찾은 사례로, 판정 근거는 아닙니다</span></dd></> : null}
    <dt>법무 검토</dt><dd>{legalCheckMessages.length
      ? <><span className="report-glance__pill report-glance__pill--legal">필요</span>{legalCheckMessages.map((message) => <span key={message} className="report-glance__note">{message}</span>)}</>
      : <span className="report-glance__pill">필요 없음</span>}</dd>
  </dl>;
}

function unique<T extends { key: string }>(items: T[]): T[] {
  const seen = new Set<string>();
  return items.filter((item) => (seen.has(item.key) ? false : (seen.add(item.key), true)));
}
