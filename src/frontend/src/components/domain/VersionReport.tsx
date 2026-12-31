import type { ReactNode } from "react";
import type { ReviewFlowApi } from "../../api/reviewFlowApi";
import { mapReviewFindingToDomain } from "../../api/reviewFlowMappers";
import type { ReportVersion } from "../../api/reviewFlowTypes";
import { ChunkNamesContext, useRunChunkNames } from "./chunkNamesContext";
import { violationPhrases } from "./evidenceFormat";
import { MarkedText } from "./MarkedText";
import { ReportGlance } from "./ReportGlance";
import { LegalCheckMark } from "./LegalCheckMark";
import { categoryLabel, decisionLabel, dotDateTime } from "./reportFormat";
import { ReportFindings } from "./ReportFindings";

export interface VersionReportMeta { title: string; category: string; author: string }

/** 한 버전의 보고서 (읽기 전용). 나란히 볼 때는 칸마다 높이를 맞추려고 구역 순서가 늘 같다: 머리글 → 문구 → 요약 → 근거 → 법무 의견 */
export function VersionReport({ version, meta, reviewFlow, legalView = false, bar, label, showOpinion = true, opinionSlot }: { version: ReportVersion; meta: VersionReportMeta; reviewFlow?: ReviewFlowApi | null; legalView?: boolean; /** 비교 화면의 맨 위 줄 (최신 버전 / 이전 버전 고르기) */ bar?: ReactNode; label: string; showOpinion?: boolean; /** 법무 비교 화면: 이 버전에 쓰는 의견란. 법무 의견 자리(맨 아래)에 넣어 어느 버전 의견인지 분명하게 한다 */ opinionSlot?: ReactNode }) {
  const chunkNames = useRunChunkNames(reviewFlow, version.runId);
  const findings = version.findings.map(mapReviewFindingToDomain);
  const suitable = version.decision === "SUITABLE";
  // 12/31 B안: 마케팅 부적합만 한눈에 보기와 걸린 표현 칠하기 (BackendReportSheet와 같음)
  const glance = !legalView && !suitable && findings.length > 0;
  const phrases = glance ? violationPhrases(findings.map((finding) => finding.reason), version.reviewedText) : [];
  const opinion = showOpinion && version.legal?.legalStatus === "OPINION_SENT" ? version.legal : null;
  return <article className="card ai-report-sheet version-report" aria-label={label}>
    {bar ? <div className="version-report__bar">{bar}</div> : null}
    <header className="ai-report-sheet__header">
      <div>
        <div className="ai-report-chips"><span className="ai-report-chip">{version.version}차 심의{version.stage === "RA_RECHECK" ? " · 추천 문구" : ""}</span>{version.legalCheckFlags?.length ? <LegalCheckMark /> : null}</div>
        <h2>{meta.title}</h2>
        <dl className="ai-report-facts">
          <div><dt className="sr-only">분류</dt><dd>{categoryLabel[meta.category] ?? meta.category}</dd></div>
          <div><dt>작성자</dt><dd>{meta.author}</dd></div>
          {version.createdAt ? <div><dt>심의일</dt><dd>{dotDateTime(version.createdAt)}</dd></div> : null}
          {bar ? null : <div><dt>버전</dt><dd>v{version.version}</dd></div>}
        </dl>
      </div>
      <div className={suitable ? "ai-report-verdict ai-report-verdict--suitable" : "ai-report-verdict ai-report-verdict--unsuitable"}><span>판정 결과</span><strong>{decisionLabel(version.decision)}</strong></div>
    </header>
    <section className="ai-report-sheet__section version-report__copy"><h3>검토한 광고 문구</h3><p className="ai-report-copybox report-copy"><MarkedText text={version.reviewedText} marks={phrases} className="violation-mark" /></p></section>
    {/* 12/31: '검토 요약'(판단 근거와 같은 글)은 뺀다. 나란히 볼 때 칸 줄을 맞추려고 자리는 늘 둔다 (적합·법무는 빈 자리) */}
    {glance ? <section className="ai-report-sheet__section ai-report-sheet__section--summary version-report__summary"><h3>한눈에 보기</h3><ReportGlance findings={findings} legalCheckMessages={(version.legalCheckFlags ?? []).map((flag) => flag.message)} /></section>
      : <div className="version-report__summary version-report__summary--empty" aria-hidden="true" />}
    <section className="ai-report-sheet__section version-report__findings"><h3>판단 근거 및 개선 의견</h3>
      <ChunkNamesContext.Provider value={legalView ? { ...chunkNames, showPages: true } : chunkNames}>
        {version.improvementNote ? <p>{version.improvementNote}</p> : null}
        {findings.length ? <ReportFindings findings={findings} showPaths={legalView} /> : !version.improvementNote ? <p className="ai-report-muted">연결된 AI 근거가 없습니다.</p> : null}
      </ChunkNamesContext.Provider>
      {/* 의견란은 근거 바로 아래에 붙인다. 옆 칸 근거가 길어도 빈칸 없이 이어지게 (위쪽 구역 줄 맞춤은 그대로) */}
      {opinionSlot ? <div className="version-report__opinion--slot" role="region" aria-label="이 버전에 대한 검토 의견">{opinionSlot}</div> : null}
    </section>
    {opinion && !opinionSlot ? <section className="ai-report-sheet__section version-report__opinion"><h3>법무팀 검토 의견</h3><p className="ai-report-copybox ai-report-copybox--opinion report-copy">{opinion.reason}</p><p className="version-report__by">{[opinion.reviewer?.name, dotDateTime(opinion.decidedAt)].filter(Boolean).join(" · ")}</p></section> : null}
  </article>;
}
