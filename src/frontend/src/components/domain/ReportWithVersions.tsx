import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { toApiError } from "../../api/errors";
import type { ReviewFlowApi } from "../../api/reviewFlowApi";
import type { ReportVersion, ReportVersions, ReviewReport } from "../../api/reviewFlowTypes";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { VersionReport, type VersionReportMeta } from "./VersionReport";

/** 보고서와 버전 비교 (시안 VH-5~7·14·15·22). 오른쪽 끝 [‹ 이전 버전]을 누르면 이전 버전이 밀려 나와 나란히 보인다.
 * 하단 버튼(footer)은 비교를 여닫아도 그대로 있다. 법무 의견란(side)은 비교 중에 보고 있는(최신) 버전 보고서 맨 아래로 들어간다
 * (12/22 멘토링: 바깥에 떠 있으면 어느 버전 의견인지 모호). 쓰던 의견은 부모 화면이 들고 있어 자리를 옮겨도 남는다. */
export function ReportWithVersions({ report, meta, reviewFlow, loadVersions, legalView = false, sheet, footer, side, sideLabel = "검토 의견" }: { report: ReviewReport; meta: VersionReportMeta; reviewFlow?: ReviewFlowApi | null; loadVersions: () => Promise<ReportVersions>; legalView?: boolean; sheet: ReactNode; footer?: ReactNode; side?: ReactNode; /** 옆 칸 이름. 마케팅은 사내 규칙 */ sideLabel?: string }) {
  const [open, setOpen] = useState(false);
  const [versions, setVersions] = useState<ReportVersions | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picked, setPicked] = useState<number | null>(null);
  const request = useRef(0);
  const load = useCallback(() => {
    const id = ++request.current;
    setError(null);
    loadVersions().then((value) => { if (id === request.current) setVersions(value); }, (cause) => { if (id === request.current) setError(toApiError(cause).message); });
  }, [loadVersions]);
  // 다른 보고서로 바뀌면 받아 둔 이력을 버린다
  useEffect(() => { setVersions(null); setPicked(null); setOpen(false); return () => { request.current += 1; }; }, [report.runId, loadVersions]);
  const show = () => { setOpen(true); if (!versions) load(); };

  const older = versions?.items.filter((item) => item.version < report.version) ?? [];
  const previous = older.find((item) => item.version === picked) ?? older[0];
  const current: ReportVersion = versions?.items.find((item) => item.version === report.version) ?? { ...report, createdAt: null, legal: null };
  const isLatest = !versions?.latestVersion || versions.latestVersion === report.version;
  const closeButton = <button type="button" className="icon-button" aria-label="이전 버전 닫기" title="닫기" onClick={() => setOpen(false)}><Icon name="chevronRight" /></button>;

  return <>
    <div className={`report-layout${legalView ? " report-layout--legal" : side ? " report-layout--side" : ""}${open ? " is-open" : ""}`}>
      <div className="report-layout__sheet" hidden={open}>{sheet}</div>
      {open ? <div className="report-layout__columns">
        <VersionReport version={current} meta={meta} reviewFlow={reviewFlow} legalView={legalView} label="보고 있는 보고서" showOpinion={!legalView} opinionSlot={legalView && side ? side : undefined}
          bar={<div className="version-report__title"><b>{isLatest ? "최신 버전" : "보고 있는 버전"}</b><span className="version-no version-no--current">v{report.version}</span></div>} />
        {previous ? <VersionReport key={previous.runId} version={previous} meta={meta} reviewFlow={reviewFlow} legalView={legalView} label="이전 버전 보고서"
          bar={<><div className="version-report__title"><b>이전 버전</b><div className="version-report__picks" role="group" aria-label="비교할 버전">{older.map((item) => <button key={item.version} type="button" className={item === previous ? "is-on" : undefined} aria-pressed={item === previous} onClick={() => setPicked(item.version)}>v{item.version}</button>)}</div></div>{closeButton}</>} />
          : <section className="card ai-report-sheet version-report version-report--state" aria-label="이전 버전 보고서">
            <div className="version-report__bar"><div className="version-report__title"><b>이전 버전</b></div>{closeButton}</div>
            <div className="version-report__state">{error ? <><p role="alert">이전 버전을 불러오지 못했습니다. {error}</p><Button variant="secondary" onClick={load}>다시 시도</Button></> : versions ? <p>이전 버전이 없습니다.</p> : <p role="status">이전 버전을 불러오는 중</p>}</div>
          </section>}
      </div> : null}
      {footer ? <div className="report-layout__footer">{footer}</div> : null}
      {/* 마케팅의 사내 규칙 칸은 버전 비교 중엔 숨겨 두 보고서를 넓게 본다 */}
      {side && !open ? <aside className="report-layout__side" aria-label={sideLabel}>{side}</aside> : null}
    </div>
    {report.version > 1 && !open ? <button type="button" className="version-tab" aria-label="이전 버전과 나란히 보기" onClick={show}><Icon name="chevronLeft" /><span>이전 버전</span></button> : null}
  </>;
}
