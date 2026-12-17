import { readableReason } from "./evidenceFormat";
import { useState, type ReactNode } from "react";
import type { DataProvider } from "../../types/api";
import type { ReviewDetail, ReviewWorkflowRole } from "../../types/domain";
import { Badge } from "../ui/Badge";
import { EvidenceCard } from "./EvidenceCard";
import { LegalCheckMark } from "./LegalCheckMark";
import { ChunkNamesContext, useRunChunkNames } from "./chunkNamesContext";
import { ReviewAttachments } from "./ReviewAttachments";
import { categoryLabel, decisionLabel, dotDate, legalStatusLabel } from "./reportFormat";

/** 실제 API 보고서를 카드 한 장(머리글 → 문구 → 요약 → 근거 → 이전 문구·법무 의견 → 하단 버튼)으로 보여준다. */
export function BackendReportSheet({ detail, reviewFlow, workflowRole, footer, legalView = false, trace }: { detail: ReviewDetail; reviewFlow?: DataProvider["reviewFlow"]; workflowRole: ReviewWorkflowRole; footer: ReactNode; trace?: ReactNode; /** 법무 검토 보고서(LG02) 모양 */ legalView?: boolean }) {
  const [tab, setTab] = useState<"report" | "trace">("report");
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
  const body = <ChunkNamesContext.Provider value={legalView ? { ...chunkNames, showPages: true } : chunkNames}>
    <section className="ai-report-sheet__section ai-report-sheet__section--summary"><h3>검토 요약</h3><p>{report.summary ? readableReason(report.summary, findings.flatMap((finding) => finding.evidence)) : "요약이 없습니다."}</p></section>
    <section className="ai-report-sheet__section"><h3>판단 근거 및 개선 의견</h3>
      {report.improvementNote ? <p>{report.improvementNote}</p> : null}
      {findings.length > 0 ? <div className="review-evidence__list">{findings.map((finding) => <article className="review-evidence__item" key={finding.id}><div className="finding-card__header"><Badge tone={finding.severity === "violation-suspected" ? "danger" : finding.severity === "ambiguous" ? "warning" : "success"}>{finding.severity === "violation-suspected" ? "위반 의심" : finding.severity === "ambiguous" ? "애매" : "안전"}</Badge><strong>{finding.phrase}</strong></div><p>{readableReason(finding.reason, finding.evidence)}</p><EvidenceCard finding={finding} /></article>)}</div>
        : !report.improvementNote ? <p className="ai-report-muted">연결된 AI 근거가 없습니다. 원문과 담당자 검토 기준을 확인해 주세요.</p> : null}
    </section>
    {detail.attachments.length > 0 ? <section className="ai-report-sheet__section ai-report-sheet__attachments"><ReviewAttachments detail={detail} reviewFlow={reviewFlow} /></section> : null}
  </ChunkNamesContext.Provider>;
  if (legalView) return <article className="card ai-report-sheet" aria-label="검토 보고서">
    <header className="ai-report-sheet__header">
      <div>
        <div className="ai-report-chips"><span className="ai-report-chip">검토 요청 · {report.version}차 {decisionLabel(report.decision)}{report.stage === "RA_RECHECK" ? " · 추천 문구" : ""}</span>{legalStatus && !opinionSent ? <span className="ai-report-chip ai-report-chip--status">{legalStatusLabel[legalStatus]}</span> : null}{opinionSent ? <span className="ai-report-chip ai-report-chip--published">검토 의견 전송 · {dotDate(detail.legal?.decidedAt)}</span> : null}</div>
        <h2>{detail.title}</h2>
        <dl className="ai-report-facts">
          <div><dt className="sr-only">분류</dt><dd>{categoryLabel[detail.category] ?? detail.category}</dd></div>
          <div><dt>작성자</dt><dd>{detail.author}</dd></div>
          <div><dt>작성일</dt><dd>{dotDate(detail.submittedAt)}</dd></div>
          <div><dt>접수일</dt><dd>{dotDate(detail.legal?.sentAt)}</dd></div>
          <div><dt>담당자</dt><dd>{detail.legal?.reviewer?.name ?? "–"}</dd></div>
          {detail.recognitionNo ? <div><dt>인정번호</dt><dd>{detail.recognitionNo}</dd></div> : null}
        </dl>
      </div>
      <div className={suitable ? "ai-report-verdict ai-report-verdict--suitable" : "ai-report-verdict ai-report-verdict--unsuitable"}><span>판정 결과</span><strong>{suitable ? "적합" : "부적합"}</strong>{report.legalCheckFlags?.length ? <LegalCheckMark /> : null}</div>
    </header>
    {trace ? <div className="report-view-tabs" role="tablist" aria-label="보고서 보기 방식">
      <button type="button" role="tab" id="report-tab-report" aria-controls="report-panel-report" aria-selected={tab === "report"} onClick={() => setTab("report")}>보고서</button>
      <button type="button" role="tab" id="report-tab-trace" aria-controls="report-panel-trace" aria-selected={tab === "trace"} onClick={() => setTab("trace")}>AI 탐색 과정</button>
    </div> : null}
    {tab === "trace" && trace ? <div role="tabpanel" id="report-panel-trace" aria-labelledby="report-tab-trace" className="ai-report-sheet__section">{trace}</div> : <div role={trace ? "tabpanel" : undefined} id={trace ? "report-panel-report" : undefined} aria-labelledby={trace ? "report-tab-report" : undefined}>
    <section className="ai-report-sheet__section"><h3>검토한 광고 문구</h3><p className="ai-report-copybox report-copy">{report.reviewedText}</p></section>
    {previous ? <section className="ai-report-sheet__section"><h3>이전 문구 (v{previous.version} · {previous.version}차 {decisionLabel(previous.decision)})</h3><p className="ai-report-copybox ai-report-copybox--previous report-copy">{previous.reviewedText}</p></section> : null}
    {body}
    {opinionSent && detail.legalOpinion ? <section className="ai-report-sheet__section"><h3>보낸 의견</h3><p className="ai-report-copybox ai-report-copybox--opinion report-copy">{detail.legalOpinion}</p></section> : null}
    </div>}
    {footer ? <div className="ai-report-sheet__footer">{footer}</div> : null}
  </article>;
  return <article className="card ai-report-sheet" aria-label="AI 심의 보고서">
    <header className="ai-report-sheet__header">
      <div>
        <div className="ai-report-chips"><span className="ai-report-chip">{report.version}차 심의{report.stage === "RA_RECHECK" ? " · 추천 문구" : ""}</span>{report.legalCheckFlags?.length ? <LegalCheckMark /> : null}{detail.closeType === "CANCELED" ? <span className="ai-report-chip ai-report-chip--muted">취소됨 · {dotDate(detail.processedAt)}</span> : detail.closeType === "PUBLISHED" ? <span className="ai-report-chip ai-report-chip--published">게시 완료 · {dotDate(detail.processedAt)}</span> : null}</div>
        <h2>{detail.title}</h2>
        <dl className="ai-report-facts">
          <div><dt className="sr-only">분류</dt><dd>{categoryLabel[detail.category] ?? detail.category}</dd></div>
          <div><dt>작성자</dt><dd>{detail.author}</dd></div>
          <div><dt>작성일</dt><dd>{dotDate(detail.submittedAt)}</dd></div>
          {detail.recognitionNo ? <div><dt>인정번호</dt><dd>{detail.recognitionNo}</dd></div> : null}
          {report.version > 1 ? <div><dt>버전</dt><dd>v{report.version}</dd></div> : null}
        </dl>
        {detail.legal?.legalStatus === "OPINION_SENT" ? <div className="ai-report-chips ai-report-chips--after"><span className="ai-report-chip ai-report-chip--arrived">검토 의견 도착 · {dotDate(detail.legal.decidedAt)}</span></div> : null}
      </div>
      <div className={suitable ? "ai-report-verdict ai-report-verdict--suitable" : "ai-report-verdict ai-report-verdict--unsuitable"}><span>판정 결과</span><strong>{suitable ? "적합" : "부적합"}</strong></div>
    </header>
    <section className="ai-report-sheet__section"><h3>검토한 광고 문구</h3><p className="ai-report-copybox report-copy">{report.reviewedText}</p></section>
    {body}
    {previous || opinionSent ? <section className="ai-report-sheet__section" aria-label="이전 문구와 법무 의견">
      {previous ? <><h3>이전 문구 (v{previous.version} · {previous.version}차 {decisionLabel(previous.decision)})</h3><p className="ai-report-copybox ai-report-copybox--previous report-copy">{previous.reviewedText}</p></> : null}
      {opinionSent ? <div className="ai-report-legal"><h3 className="ai-report-legal__label"><span>법무팀 검토 의견</span><span className="ai-report-status ai-report-status--arrived">{legalStatusLabel.OPINION_SENT}</span></h3>{detail.legalOpinion && workflowRole !== "legal" ? <p className="ai-report-copybox ai-report-copybox--opinion report-copy">{detail.legalOpinion}</p> : null}</div> : null}
    </section> : null}
    {footer ? <div className="ai-report-sheet__footer">{footer}</div> : null}
  </article>;
}

