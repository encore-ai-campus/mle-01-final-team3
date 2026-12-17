import { useCallback, useMemo, useRef, useState } from "react";
import { createMockSuggestionChat, type MockScenario } from "../api/mockSuggestionChat";
import { SuggestionChatDialog, type SuggestionChatReview } from "../components/domain/SuggestionChatDialog";
import { Button } from "../components/ui/Button";
import { Icon } from "../components/ui/Icon";

const review: SuggestionChatReview = {
  title: "여주즙 온라인 광고", version: 1, categoryLabel: "일반식품", healthFunctional: false,
  reviewedText: "혈당 관리에 도움을 주는 여주즙",
  findings: [{ phrase: "혈당 관리에 도움을 주는", reason: "일반식품은 별도 허용 요건을 갖추지 않으면 건강기능식품처럼 기능성을 광고할 수 없습니다.", basis: "식품 등의 표시·광고에 관한 법률 제8조제1항제3호" }],
  productInfo: { MAIN_INGREDIENT: "여주" },
};
const scenarios: [MockScenario, string][] = [["auto", "자동 (입력 내용에 따라)"], ["suggested", "추천 성공"], ["partial", "추천 성공 (일부 탈락)"], ["needs-info", "정보 필요"], ["unsafe", "모두 검증 탈락"], ["failed", "시스템 오류"], ["privacy", "가드레일: 개인정보"], ["harmful", "가드레일: 유해한 내용"]];

/** 로컬 개발에서만 열리는 미리보기(/chat-preview). 서버 없이 가짜 응답으로 AI 추천 문구 창을 확인한다. */
export function ChatPreviewPage({ waitMs }: { waitMs?: number }) {
  const [open, setOpen] = useState(false);
  const [scenario, setScenario] = useState<MockScenario>("auto");
  const [failRecheck, setFailRecheck] = useState(false);
  const [status, setStatus] = useState({ running: false, hasSuggestion: false });
  const [rechecked, setRechecked] = useState<string | null>(null);
  const scenarioRef = useRef<MockScenario>("auto");
  const api = useMemo(() => createMockSuggestionChat(() => scenarioRef.current, waitMs), [waitMs]);
  const close = useCallback(() => setOpen(false), []);
  return <main className="page-stack chat-preview">
    <div className="page-header"><div><h1>AI 추천 문구 창 미리보기</h1><p>백엔드와 Agent를 연결하지 않고 가짜 응답으로 보여줍니다.</p></div></div>
    <section className="card"><h2>{review.title}</h2><p>{review.version}차 심의 부적합 · {review.reviewedText}</p>
      <div className="note"><Icon name="info" size={16} /><span role="status">{rechecked ? `재심의를 요청했습니다: ${rechecked}` : status.running ? "추천 문구를 만들고 있습니다. 창을 닫아도 계속 진행됩니다." : status.hasSuggestion ? "추천 문구가 준비되었습니다." : "[AI 추천 요청]을 누르면 추천 문구 창이 열립니다."}</span></div>
      <div className="actions"><Button onClick={() => { setRechecked(null); setOpen(true); }}>{status.running ? "진행 과정 보기" : status.hasSuggestion ? "추천 문구 보기" : "AI 추천 요청"}</Button></div>
    </section>
    <aside className="chat-preview__controls" aria-label="미리보기 설정"><label>다음 응답 <select value={scenario} onChange={(event) => { const next = event.target.value as MockScenario; scenarioRef.current = next; setScenario(next); }}>{scenarios.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label><label><input type="checkbox" checked={failRecheck} onChange={(event) => setFailRecheck(event.target.checked)} /> 재심의 요청 실패</label></aside>
    <SuggestionChatDialog open={open} review={review} api={api} onClose={close} onStatusChange={setStatus} onRecheck={async ({ text }) => {
      await new Promise((resolve) => setTimeout(resolve, waitMs ?? 600));
      if (failRecheck) throw new Error("preview");
      setRechecked(text);
      setOpen(false);
    }} />
  </main>;
}
