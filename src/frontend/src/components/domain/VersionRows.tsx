import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import type { ReportVersion, ReportVersions } from "../../api/reviewFlowTypes";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { LegalCheckMark } from "./LegalCheckMark";
import { decisionLabel } from "./reportFormat";

/** 2026-12-16T14:45… → 12.16 14:45 */
const shortTime = (value: string | null) => value ? `${value.slice(5, 10).replace("-", ".")} ${value.slice(11, 16)}` : "";

/** 검토함에서 화살표로 펼친 이전 버전 줄 (시안 VH-2~4·13·20·21). 버전·판정·문구·날짜만, 법무 의견이 있으면 작은 글씨로 한 줄 */
export function VersionRows({ currentVersion, load, linkTo, showCheckMark = false }: { currentVersion: number; load: () => Promise<ReportVersions>; linkTo: (version: number) => string; /** 법무 검토함에서만 "법무 검토 필요" 아이콘 */ showCheckMark?: boolean }) {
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
  if (failed) return <div className="version-rows__state" role="alert"><span><Icon name="info" size={16} />이전 버전을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.</span><Button variant="secondary" onClick={retry}>다시 시도</Button></div>;
  if (!items) return <p className="version-rows__state" role="status">이전 버전을 불러오는 중</p>;
  return <ul className="version-rows" aria-label="이전 버전">{items.map((item) => <li key={item.version}>
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M6 4v8a3 3 0 0 0 3 3h9" /><path d="M14.5 11l4 4-4 4" /></svg>
    <span className="version-no">v{item.version}</span>
    <span className={`version-rows__decision version-rows__decision--${item.decision === "SUITABLE" ? "ok" : "bad"}`}>{decisionLabel(item.decision)}</span>
    <span className="version-rows__text">{item.reviewedText}{showCheckMark && item.legalCheckFlags?.length ? <LegalCheckMark iconOnly /> : null}{item.legal?.reason ? <small>법무팀 의견: {item.legal.reason}</small> : null}</span>
    <span className="inbox-date">{shortTime(item.createdAt)}</span>
    <Link className="button button--secondary" to={linkTo(item.version)} aria-label={`v${item.version} 보고서 보기`}>보고서 보기</Link>
  </li>)}</ul>;
}
