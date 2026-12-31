import { violationPhrases } from "./evidenceFormat";
import type { LibraryApi } from "../../api/libraryApi";
import { LawOriginalDialog } from "./LawOriginalDialog";
import { ReportGlance } from "./ReportGlance";
import { useState, type ReactNode } from "react";
import type { DataProvider } from "../../types/api";
import type { ReviewDetail, ReviewWorkflowRole } from "../../types/domain";
import { ReportFindings } from "./ReportFindings";
import { LegalCheckMark } from "./LegalCheckMark";
import { MarkedText } from "./MarkedText";
import { ChunkNamesContext, useRunChunkNames } from "./chunkNamesContext";
import { ReviewAttachments } from "./ReviewAttachments";
import { categoryLabel, decisionLabel, dotDateTime, legalStatusLabel } from "./reportFormat";

/** 실제 API 보고서를 카드 한 장(머리글 → 문구 → 요약 → 근거 → 이전 문구·법무 의견 → 하단 버튼)으로 보여준다. */
export function BackendReportSheet({ detail, reviewFlow, library, workflowRole, footer, legalView = false, trace, ruleCheck, marks = [] }: { detail: ReviewDetail; reviewFlow?: DataProvider["reviewFlow"]; /** 마케팅 보고서: 근거 법령 원문 팝업 (12/31) */ library?: LibraryApi; workflowRole: ReviewWorkflowRole; footer: ReactNode; trace?: ReactNode; /** 법무 보고서의 '사내 규칙 확인' 칸 */ ruleCheck?: ReactNode; /** 광고 문구에서 밑줄 칠 표현 (걸린 사내 규칙) */ marks?: string[]; /** 법무 검토 보고서(LG02) 모양 */ legalView?: boolean }) {
  const [tab, setTab] = useState<"report" | "trace">("report");
  const [lawId, setLawId] = useState<string | null>(null);
  // 탈락 후보 기록에 조문 이름을 붙이려고, 이 보고서를 만든 심의의 진행 기록을 읽는다
  const chunkNames = useRunChunkNames(reviewFlow, detail.backendReport?.runId);
  const report = detail.backendReport;
  if (!report) return null;
  const previous = detail.previousBackendReport;
  const findings = detail.findings ?? [];
  const suitable = report.decision === "SUITABLE";
  const legalStatus = detail.legal?.legalStatus;
  // 법무팀이 검토 의견을 보낸 뒤(검토 완료)에만 "법무팀 검토 의견" 구역을 보여 준다
  const opinionSent = legalStatus === "OPINION_SENT";
  // 12/31 B안: 마케팅 보고서만 근거 법령 원문 팝업과 걸린 표현 칠하기 (법무 보고서는 검토 요약만 뺀다)
  const onOpenLaw = !legalView && library ? setLawId : undefined;
  const phrases = !legalView && !suitable ? violationPhrases(findings.map((finding) => finding.reason), report.reviewedText) : [];
  const body = <ChunkNamesContext.Provider value={legalView ? { ...chunkNames, showPages: true } : chunkNames}>
    {/* 12/31: '검토 요약'은 판단 근거 글과 같아서 뺀다. 마케팅 부적합은 그 자리에 한눈에 보기 (적합은 없음) */}
    {!legalView && !suitable && findings.length > 0 ? <section className="ai-report-sheet__section ai-report-sheet__section--summary"><h3>한눈에 보기</h3><ReportGlance findings={findings} legalCheckMessages={(report.legalCheckFlags ?? []).map((flag) => flag.message)} onOpenLaw={onOpenLaw} /></section> : null}
    <section className="ai-report-sheet__section"><h3>판단 근거 및 개선 의견</h3>
      {report.improvementNote ? <p>{report.improvementNote}</p> : null}
      {findings.length > 0 ? <ReportFindings findings={findings} showPaths={legalView} onOpenLaw={onOpenLaw} />
        : !report.improvementNote ? <p className="ai-report-muted">연결된 AI 근거가 없습니다. 원문과 담당자 검토 기준을 확인해 주세요.</p> : null}
    </section>
    {detail.attachments.length > 0 ? <section className="ai-report-sheet__section ai-report-sheet__attachments"><ReviewAttachments detail={detail} reviewFlow={reviewFlow} /></section> : null}
  </ChunkNamesContext.Provider>;
  if (legalView) return <article className="card ai-report-sheet" aria-label="검토 보고서">
    <header className="ai-report-sheet__header">
      <div>
        <div className="ai-report-chips"><span className="ai-report-chip">검토 요청 · {report.version}차 {decisionLabel(report.decision)}{report.stage === "RA_RECHECK" ? " · 추천 문구" : ""}</span>{legalStatus && !opinionSent ? <span className="ai-report-chip ai-report-chip--status">{legalStatusLabel[legalStatus]}</span> : null}{opinionSent ? <span className="ai-report-chip ai-report-chip--published">검토 의견 전송 · {dotDateTime(detail.legal?.decidedAt)}</span> : null}</div>
        <h2>{detail.title}</h2>
        <dl className="ai-report-facts">
          <div><dt className="sr-only">분류</dt><dd>{categoryLabel[detail.category] ?? detail.category}</dd></div>
          <div><dt>작성자</dt><dd>{detail.author}</dd></div>
          <div><dt>작성일</dt><dd>{dotDateTime(detail.submittedAt)}</dd></div>
          {/* 12/24: 받은 시각 대신 담당자가 처음 열어 검토를 시작한 시각. 아직이면 – */}
          <div><dt>검토 시작일</dt><dd>{dotDateTime(detail.legal?.startedAt) || "–"}</dd></div>
          <div><dt>담당자</dt><dd>{detail.legal?.reviewer?.name ?? "–"}</dd></div>
          {detail.recognitionNo ? <div><dt>인정번호</dt><dd>{detail.recognitionNo}</dd></div> : null}
          {/* 실제 값. 법무가 광고 문구와 비교할 때 본다. 입력했을 때만 */}
          {detail.netWeight ? <div><dt>내용량</dt><dd>{detail.netWeight}</dd></div> : null}
          {detail.shelfLife ? <div><dt>소비기한</dt><dd>{detail.shelfLife}</dd></div> : null}
        </dl>
      </div>
      <div className={suitable ? "ai-report-verdict ai-report-verdict--suitable" : "ai-report-verdict ai-report-verdict--unsuitable"}><span>판정 결과</span><strong>{suitable ? "적합" : "부적합"}</strong>{report.legalCheckFlags?.length ? <LegalCheckMark /> : null}</div>
    </header>
    {trace ? <div className="report-view-tabs" role="tablist" aria-label="보고서 보기 방식">
      <button type="button" role="tab" id="report-tab-report" aria-controls="report-panel-report" aria-selected={tab === "report"} onClick={() => setTab("report")}>보고서</button>
      <button type="button" role="tab" id="report-tab-trace" aria-controls="report-panel-trace" aria-selected={tab === "trace"} onClick={() => setTab("trace")}>AI 탐색 과정</button>
    </div> : null}
    {tab === "trace" && trace ? <div role="tabpanel" id="report-panel-trace" aria-labelledby="report-tab-trace" className="ai-report-sheet__section">{trace}</div> : <div role={trace ? "tabpanel" : undefined} id={trace ? "report-panel-report" : undefined} aria-labelledby={trace ? "report-tab-report" : undefined}>
    <section className="ai-report-sheet__section"><h3>검토한 광고 문구</h3><p className="ai-report-copybox report-copy"><MarkedText text={report.reviewedText} marks={marks} /></p></section>
    {ruleCheck ? <section className="ai-report-sheet__section">{ruleCheck}</section> : null}
    {previous ? <section className="ai-report-sheet__section"><h3>이전 문구 v{previous.version} ({previous.version}차 {decisionLabel(previous.decision)})</h3><p className="ai-report-copybox ai-report-copybox--previous report-copy">{previous.reviewedText}</p></section> : null}
    {body}
    </div>}
    {footer ? <div className="ai-report-sheet__footer">{footer}</div> : null}
  </article>;
  return <article className="card ai-report-sheet" aria-label="AI 심의 보고서">
    <header className="ai-report-sheet__header">
      <div>
        <div className="ai-report-chips"><span className="ai-report-chip">{report.version}차 심의{report.stage === "RA_RECHECK" ? "(추천 문구)" : ""}</span>{report.legalCheckFlags?.length ? <LegalCheckMark /> : null}{detail.closeType === "CANCELED" ? <span className="ai-report-chip ai-report-chip--muted">취소됨</span> : null}</div>
        {/* 12/24: 의견 도착 표시는 위쪽에 두지 않는다. 보낸 사람과 시각은 아래 의견 칸에 */}
        <h2>{detail.title}</h2>
        <dl className="ai-report-facts">
          <div><dt className="sr-only">분류</dt><dd>{categoryLabel[detail.category] ?? detail.category}</dd></div>
          <div><dt>작성자</dt><dd>{detail.author}</dd></div>
          <div><dt>작성일</dt><dd>{dotDateTime(detail.submittedAt)}</dd></div>
          {detail.recognitionNo ? <div><dt>인정번호</dt><dd>{detail.recognitionNo}</dd></div> : null}
          {/* 실제 값. 법무가 광고 문구와 비교할 때 본다. 입력했을 때만 */}
          {detail.netWeight ? <div><dt>내용량</dt><dd>{detail.netWeight}</dd></div> : null}
          {detail.shelfLife ? <div><dt>소비기한</dt><dd>{detail.shelfLife}</dd></div> : null}
          {report.version > 1 ? <div><dt>버전</dt><dd>v{report.version}</dd></div> : null}
          {/* 12/24: 게시·취소 시각은 배지 대신 정보 줄에 */}
          {detail.closeType === "PUBLISHED" ? <div><dt>게시일</dt><dd>{dotDateTime(detail.processedAt)}</dd></div> : detail.closeType === "CANCELED" ? <div><dt>취소일</dt><dd>{dotDateTime(detail.processedAt)}</dd></div> : null}
        </dl>
      </div>
      <div className={suitable ? "ai-report-verdict ai-report-verdict--suitable" : "ai-report-verdict ai-report-verdict--unsuitable"}><span>판정 결과</span><strong>{suitable ? "적합" : "부적합"}</strong></div>
    </header>
    <section className="ai-report-sheet__section"><h3>검토한 광고 문구</h3><p className="ai-report-copybox report-copy"><MarkedText text={report.reviewedText} marks={phrases} className="violation-mark" /></p>{phrases.length ? <p className="ai-report-mark-note"><mark className="violation-mark">색칠한 표현</mark>이 판단 근거에서 문제가 된 표현입니다.</p> : null}</section>
    {body}
    {previous || opinionSent ? <section className="ai-report-sheet__section" aria-label="이전 문구와 법무 의견">
      {previous ? <><h3>이전 문구 v{previous.version} ({previous.version}차 {decisionLabel(previous.decision)})</h3><p className="ai-report-copybox ai-report-copybox--previous report-copy">{previous.reviewedText}</p></> : null}
      {opinionSent ? <div className="ai-report-legal"><h3 className="ai-report-legal__label"><span>법무팀 검토 의견</span><span className="ai-report-status ai-report-status--arrived">{legalStatusLabel.OPINION_SENT}</span></h3>{workflowRole !== "legal" && (detail.legal?.reviewer?.name || detail.legal?.decidedAt) ? <p className="ai-report-legal__by">{detail.legal?.reviewer?.name ? <span>{detail.legal.reviewer.name}</span> : null}{detail.legal?.decidedAt ? <span>{dotDateTime(detail.legal.decidedAt)}</span> : null}</p> : null}{detail.legalOpinion && workflowRole !== "legal" ? <p className="ai-report-copybox ai-report-copybox--opinion report-copy">{detail.legalOpinion}</p> : null}</div> : null}
    </section> : null}
    {footer ? <div className="ai-report-sheet__footer">{footer}</div> : null}
    {library && !legalView ? <LawOriginalDialog api={library} provisionId={lawId} onClose={() => setLawId(null)} notFoundText="자료실에 원문이 없는 근거입니다. 현행 법률·시행령·시행규칙·고시의 조문만 볼 수 있습니다." /> : null}
  </article>;
}

