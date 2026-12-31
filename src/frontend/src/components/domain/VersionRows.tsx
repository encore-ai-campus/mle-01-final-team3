import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import type { ReportVersion, ReportVersions } from "../../api/reviewFlowTypes";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { LegalCheckMark } from "./LegalCheckMark";
import { decisionLabel } from "./reportFormat";

/** 2026-12-16T14:45… → 2026.12.16 (윗줄 날짜 칸과 같은 모양, 시각은 보고서에서) */
const dateOf = (value: string | null) => value ? value.slice(0, 10).replaceAll("-", ".") : "";

/** 검토함에서 화살표로 펼친 이전 버전 줄 (시안 VH-2~4·13·20·21). 버전·판정·문구·날짜만, 법무 의견이 있으면 작은 글씨로 한 줄.
 *  12/24: 표의 진짜 행으로 그려, 날짜는 윗줄 날짜 칸 아래, [보고서 보기]는 맨 끝 칸에 맞춘다 */
export function VersionRows({ currentVersion, load, linkTo, showCheckMark = false, columnCount, dateColumn }: { currentVersion: number; load: () => Promise<ReportVersions>; linkTo: (version: number) => string; /** 법무 검토함에서만 "법무 검토 필요" 아이콘 */ showCheckMark?: boolean; /** 표의 칸 수 */ columnCount: number; /** 날짜를 놓을 칸 (0부터) */ dateColumn: number }) {
  const [items, setItems] = useState<ReportVersion[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((value) => value + 1), []);
  useEffect(() => {
    let active = true;
    setFailed(false);
    load().then((value) => { if (active) setItems(value.items.filter((item) => item.version < currentVersion)); }, () => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [load, currentVersion, attempt]);
  if (failed) return <tr className="version-row version-row--state"><td colSpan={columnCount}><div className="version-rows__state" role="alert"><span><Icon name="info" size={16} />이전 버전을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.</span><Button variant="secondary" onClick={retry}>다시 시도</Button></div></td></tr>;
  if (!items) return <tr className="version-row version-row--state"><td colSpan={columnCount}><p className="version-rows__state" role="status">이전 버전을 불러오는 중</p></td></tr>;
  const gap = Math.max(0, columnCount - dateColumn - 2);
  return <>{items.map((item) => <tr key={item.version} className="version-row" aria-label={`이전 버전 v${item.version}`}>
    <td colSpan={dateColumn}><div className="version-row__main">
      <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M6 4v8a3 3 0 0 0 3 3h9" /><path d="M14.5 11l4 4-4 4" /></svg>
      <span className="version-no">v{item.version}</span>
      <span className={`version-rows__decision version-rows__decision--${item.decision === "SUITABLE" ? "ok" : "bad"}`}>{decisionLabel(item.decision)}</span>
      <span className="version-rows__text">{item.reviewedText}{showCheckMark && item.legalCheckFlags?.length ? <LegalCheckMark iconOnly /> : null}{item.legal?.reason ? <small>법무팀 의견: {item.legal.reason}</small> : null}</span>
    </div></td>
    <td><span className="inbox-date">{dateOf(item.createdAt)}</span></td>
    {gap ? <td colSpan={gap} /> : null}
    <td><Link className="button button--secondary dashboard-open" to={linkTo(item.version)} aria-label={`v${item.version} 보고서 보기`}>보고서 보기</Link></td>
  </tr>)}</>;
}
