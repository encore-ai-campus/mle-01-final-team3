import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { BASE_COPY_MAX, CHAT_STEPS, emphasisLabel, type DraftCheck, type DraftCheckResult, guardrailTitle, missingInfo, neededInfoField, type ChatRequest, type ChatResult, type Emphasis, type NeededInfo, type ProductInfo, type RestoredTurn, type SuggestionBasis, type SuggestionChatApi } from "../../api/suggestionChat";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { generalFoodClaimReason } from "../../utils/candidateSafety";
import { violationPhrases } from "./evidenceFormat";

const COPY_MAX = BASE_COPY_MAX;
const SLOW_SECONDS = 45;
const PRIVACY_HIDDEN = "개인정보가 포함된 입력이라 표시하지 않습니다.";
const NEEDS_INFO_MESSAGE = "제품 정보가 부족해 추천 문구를 만들 수 없습니다.";

export interface SuggestionChatReview {
  title: string;
  version: number;
  categoryLabel: string;
  healthFunctional: boolean;
  reviewedText: string;
  findings: { phrase: string; reason: string; basis: string | null }[];
  productInfo: ProductInfo;
  /** 처음 제출한 원재료. 보완한 원재료가 없을 때 제품 정보에 보여 준다. */
  mainIngredients?: string[];
}

interface Turn {
  id: number;
  userText: string;
  baseText: string | null;
  request: ChatRequest;
  status: "running" | "done";
  seconds: number;
  /** 진행 단계 (CHAT_STEPS 번호) */
  step?: number;
  /** 추천 모델이 만들고 있는 문구 수 (SSE). 내용은 검사를 통과한 뒤에만 보인다 */
  drafts?: number;
  /** 문구별 검사 상태 (몇 번째 문구 → 검사 중·통과·제외) */
  checks?: Record<number, { result: DraftCheckResult; text?: string }>;
  result?: ChatResult;
  runId?: string;
  /** 이 추천의 문구로 재심의할 수 있는지. 재심의·닫기로 닫힌 추천은 false */
  canRecheck: boolean;
}
interface Picked { turnId: number; index: number; text: string; runId: string }

export interface SuggestionChatDialogProps {
  open: boolean;
  review: SuggestionChatReview;
  api: SuggestionChatApi;
  onClose: () => void;
  /** 확인창에서 [재심의]를 눌렀을 때만 부른다. runId는 고른 문구가 들어 있던 추천이다. 실패하면 예외를 던진다. */
  onRecheck: (input: { text: string; edited: boolean; runId: string }) => Promise<void>;
  /** 창을 닫아도 보고서에 진행 상태를 보여 주기 위한 알림 */
  onStatusChange?: (status: { running: boolean; hasSuggestion: boolean }) => void;
  /** 추천 실행이 끝날 때마다 부른다 (보고서의 버튼 상태를 새로 읽기 위해) */
  onResult?: () => void;
  /** 처음 열 때 되살릴 추천 기록 (오래된 순). 처음 한 번만 읽는다. */
  history?: RestoredTurn[];
}

/** 창을 닫아도 대화와 수정 중인 문구가 남도록, 부모는 이 컴포넌트를 없애지 말고 open만 바꾼다. */
export function SuggestionChatDialog({ open, review, api, onClose, onRecheck, onStatusChange, onResult, history }: SuggestionChatDialogProps) {
  const id = useId();
  const avoided = useMemo(() => review.findings.length ? violationPhrases(review.findings.map((finding) => finding.reason), review.reviewedText) : [], [review.findings, review.reviewedText]);
  const nextId = useRef(1);
  const [turns, setTurns] = useState<Turn[]>(() => (history ?? []).map((item) => restoredTurn(item, nextId.current++)));
  const [productInfo, setProductInfo] = useState<ProductInfo>(review.productInfo);
  // 뺀 정보는 다음 추천에도 이어 간다. 새로고침하면 마지막 추천 기록에서 되살린다
  const [pickerOpen, setPickerOpen] = useState(() => !history?.length);
  const [picked, setPicked] = useState<Picked | null>(null);
  const [copy, setCopy] = useState("");
  const [swapTo, setSwapTo] = useState<Picked | null>(null);
  const [clearAsk, setClearAsk] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [rechecking, setRechecking] = useState(false);
  const [recheckError, setRecheckError] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const resultRef = useRef(onResult);
  useEffect(() => { resultRef.current = onResult; }, [onResult]);
  const boxRef = useRef<HTMLElement>(null);
  const logRef = useRef<HTMLDivElement>(null);

  const last = turns.at(-1);
  const running = last?.status === "running";
  const hasSuggestion = turns.some((turn) => suggestionOf(turn)?.outcome === "SUGGESTED");
  const edited = picked !== null && copy !== picked.text;
  const copyError = !picked ? null : !copy.trim() ? "재심의할 문구를 입력해 주세요." : copy.length > COPY_MAX ? `${COPY_MAX.toLocaleString("ko-KR")}자까지 입력할 수 있습니다.` : null;

  useEffect(() => () => controller.current?.abort(), []);
  // 새로고침 전에 보낸 추천이 아직 실행 중이면 이어서 기다린다
  useEffect(() => {
    const pending = turns.find((turn) => turn.status === "running" && turn.runId);
    if (!pending?.runId || !api.resume || controller.current) return;
    const abort = new AbortController();
    controller.current = abort;
    finish(pending.id, pending.request, api.resume(pending.runId, { signal: abort.signal, onStep: stepOf(pending.id, abort), onDraft: draftOf(pending.id, abort), onCheck: checkOf(pending.id, abort) }), abort);
  }, []); // 처음 한 번만 실행한다
  useEffect(() => { onStatusChange?.({ running, hasSuggestion }); }, [hasSuggestion, onStatusChange, running]);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setTurns((list) => list.map((turn) => turn.status === "running" ? { ...turn, seconds: turn.seconds + 1 } : turn)), 1000);
    return () => clearInterval(timer);
  }, [running]);
  useLayoutEffect(() => {
    if (!open) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    boxRef.current?.focus();
    return () => opener?.focus();
  }, [open]);
  useLayoutEffect(() => { if (open && logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight; }, [open, turns.length, last?.status, pickerOpen]);

  /** 진행 단계 알림을 그 대화 칸에 반영한다 */
  function stepOf(turnId: number, abort: AbortController) {
    return (step: number) => { if (!abort.signal.aborted) setTurns((list) => list.map((turn) => turn.id === turnId && turn.status === "running" ? { ...turn, step } : turn)); };
  }
  /** 문구별 검사 상태를 그 대화 칸에 반영한다 */
  function checkOf(turnId: number, abort: AbortController) {
    return ({ current, text, result }: DraftCheck) => { if (!abort.signal.aborted) setTurns((list) => list.map((turn) => turn.id === turnId && turn.status === "running" && turn.checks?.[current]?.result !== "PASSED" ? { ...turn, checks: { ...turn.checks, [current]: { result, text } } } : turn)); };
  }
  /** 만드는 중인 문구 수를 그 대화 칸에 반영한다 */
  function draftOf(turnId: number, abort: AbortController) {
    return (drafts: number) => { if (!abort.signal.aborted) setTurns((list) => list.map((turn) => turn.id === turnId && turn.status === "running" ? { ...turn, drafts } : turn)); };
  }
  function finish(turnId: number, request: ChatRequest, work: Promise<ChatResult>, abort: AbortController) {
    const update = (patch: Partial<Turn>) => setTurns((list) => list.map((turn) => turn.id === turnId ? { ...turn, ...patch } : turn));
    work.then((result) => {
      if (abort.signal.aborted) return;
      // 실행이 성공한 제품 정보만 남긴다. 가드레일이 막았거나 실패한 요청의 정보는 백엔드도 저장하지 않는다.
      if (result.runStatus === "SUCCEEDED" && !result.reply) { setProductInfo(request.productInfo); }
      // 개인정보로 거절되면 화면에 적어 둔 입력도 감춘다
      const hidden = result.runStatus === "SUCCEEDED" && result.reply?.reason === "PRIVACY";
      const canRecheck = result.runStatus === "SUCCEEDED" && result.suggestion?.outcome === "SUGGESTED" && !!result.runId;
      update({ status: "done", result, runId: result.runId, canRecheck, ...(hidden ? { userText: PRIVACY_HIDDEN, baseText: null } : {}) });
      resultRef.current?.();
    }, () => {
      if (abort.signal.aborted) return;
      update({ status: "done", result: { runStatus: "FAILED", error: { code: "REQUEST_FAILED", message: "요청을 전송하지 못했습니다.", retryable: true } } });
    }).finally(() => { if (controller.current === abort) controller.current = null; });
  }
  const start = (userText: string, request: ChatRequest, replaceId?: number) => {
    const turnId = nextId.current++;
    const abort = new AbortController();
    controller.current = abort;
    setPickerOpen(false);
    setTurns((list) => [...list.filter((turn) => turn.id !== replaceId), { id: turnId, userText, baseText: request.baseCopy, request, status: "running", seconds: 0, canRecheck: false }]);
    finish(turnId, request, api.send(request, { signal: abort.signal, onStep: stepOf(turnId, abort), onDraft: draftOf(turnId, abort), onCheck: checkOf(turnId, abort) }), abort);
  };
  const requestEmphasis = (emphasis: Emphasis[], basis: SuggestionBasis, again: boolean) => {
    // 강조할 내용으로 다시 고른 정보는 뺀 정보에서 지운다
    // 12/29: 정보 입력 칸을 없앴으므로(팀 결정) 없는 정보는 늘 '빼고 추천받기'로 보낸다. 안 보내면 Agent가 정보 부족으로 멈춘다
    start(requestText(emphasis, basis === "CURRENT_TEXT" ? copy.trim() : null, again), { emphasis, baseCopy: basis === "CURRENT_TEXT" ? copy.trim() : null, productInfo, skipped: missingInfo(productInfo, review.mainIngredients) });
  };
  const put = (next: Picked) => { setPicked(next); setCopy(next.text); setSwapTo(null); setRecheckError(null); };
  // 12/24: 고른 문구를 다시 누르면 선택 해제. 직접 고친 내용이 있으면 먼저 묻는다
  const clear = () => { setPicked(null); setCopy(""); setClearAsk(false); setRecheckError(null); };
  const pick = (next: Picked) => {
    if (picked?.turnId === next.turnId && picked.index === next.index) { if (edited && copy.trim()) setClearAsk(true); else clear(); return; }
    if (edited && copy.trim()) setSwapTo(next); else put(next);
  };
  const recheck = async () => {
    setRechecking(true);
    setRecheckError(null);
    if (!picked) return;
    try { await onRecheck({ text: copy.trim(), edited, runId: picked.runId }); setConfirmOpen(false); }
    catch { setRecheckError("재심의를 요청하지 못했습니다. 다시 시도해 주세요."); setConfirmOpen(false); }
    finally { setRechecking(false); }
  };

  if (!open) return null;
  const shownInfo = Object.entries(neededInfoField) as [NeededInfo, { label: string }][];
  return <>
    <div className="dialog-backdrop chat-backdrop">
      <section ref={boxRef} tabIndex={-1} className="chat" role="dialog" aria-modal="true" aria-labelledby={`${id}-title`} onKeyDown={(event) => { if (event.key === "Escape" && !event.nativeEvent.isComposing) onClose(); }}>
        <header className="chat__header"><div><h2 id={`${id}-title`}>AI 추천 문구</h2><p>{review.title} ({review.version}차 심의 부적합)</p></div><button type="button" className="chat__close" aria-label="창 닫기" onClick={onClose}><Icon name="close" size={20} /></button></header>
        <div className="chat__body">
          <div className="chat__talk">
            <div className="chat__log" ref={logRef} tabIndex={0} role="log" aria-label="추천 대화">
              <Assistant>{/* 12/24: 이름표(작은 회색) 줄과 문구(굵게) 줄을 나누고, 설명은 한 줄 띄워 아래 */}<p className="chat-intro__copy"><small>광고 문구</small><b>{review.findings.map((finding) => `“${finding.phrase}”`).join(", ")}</b></p><p>해당 표현은 문제가 되어 부적합으로 판정되었습니다. 이 표현을 빼고 문구를 추천합니다.</p>
                {turns.length === 0 ? <EmphasisPicker healthFunctional={review.healthFunctional} again={false} canUseCurrent={false} onSubmit={requestEmphasis} /> : null}
              </Assistant>
              {turns.map((turn) => <div className="chat__turn" key={turn.id}>
                <div className="chat__me"><p>{turn.userText}</p>{/* 바탕 문구는 말풍선 문장 안에 (12/24) */}</div>
                <Assistant mood={moodOf(turn, review.healthFunctional)}><TurnBody turn={turn} request={turn.request} avoided={avoided} active={turn === last} picked={picked} healthFunctional={review.healthFunctional} onPick={pick}
                  onRetry={(request) => start(turn.userText, request, turn.id)} onAgain={() => setPickerOpen(true)} /></Assistant>
              </div>)}
              {turns.length > 0 && pickerOpen && !running ? <Assistant><EmphasisPicker healthFunctional={review.healthFunctional} again canUseCurrent={picked !== null && !copyError} onSubmit={requestEmphasis} onCancel={() => setPickerOpen(false)} /></Assistant> : null}
            </div>
          </div>
          <aside className="chat__side" aria-label="재심의할 문구와 심의 결과">
            <section className="chat__edit">
              <div className="chat__edit-head"><label htmlFor={`${id}-copy`}>재심의할 문구</label>{edited && picked ? <button type="button" className="chat__undo" aria-label="추천 문구로 되돌리기" title="추천 문구로 되돌리기" onClick={() => put(picked)}><Icon name="undo" size={18} /></button> : null}</div>
              <textarea id={`${id}-copy`} rows={4} value={copy} disabled={!picked} aria-invalid={!!copyError} aria-describedby={`${id}-copy-hint`} placeholder={picked ? "광고 문구를 입력해 주세요." : "추천 문구를 선택하면 여기에서 수정할 수 있습니다."} onChange={(event) => { setCopy(event.target.value); setRecheckError(null); }} />
              <div className="chat__edit-foot" id={`${id}-copy-hint`}>{/* 12/24: 안내 문장 없이 오류와 글자 수만 */}{copyError ? <ErrorText>{copyError}</ErrorText> : <span />}{picked ? <span>{copy.length.toLocaleString("ko-KR")} / {COPY_MAX.toLocaleString("ko-KR")}자</span> : null}</div>
              <Button disabled={!picked || !!copyError || running} onClick={() => setConfirmOpen(true)}>이 문구로 재심의</Button>
              {recheckError ? <ErrorText>{recheckError}</ErrorText> : null}
            </section>
            <div className="chat__facts">
              <section><h3>판정 결과</h3><p><span className="chat__verdict">{review.version}차 부적합</span></p></section>
              <section><h3>검토한 광고 문구</h3><p className="chat__quote">{highlight(review.reviewedText, review.findings.map((finding) => finding.phrase))}</p></section>
              <section><h3>위반 사유</h3>{review.findings.map((finding) => <p key={finding.phrase}>{finding.reason}</p>)}</section>
              <section><h3>법령 근거</h3>{[...new Set(review.findings.flatMap((finding) => finding.basis ? [finding.basis] : []))].map((basis) => <p key={basis}>{basis}</p>)}</section>
              <section><h3>제품 정보</h3><dl><div><dt>제품 유형</dt><dd>{review.categoryLabel}</dd></div>{!productInfo.MAIN_INGREDIENT && review.mainIngredients?.length ? <div><dt>원재료</dt><dd>{review.mainIngredients.join(", ")}</dd></div> : null}{shownInfo.filter(([code]) => productInfo[code]).map(([code, field]) => <div key={code}><dt>{field.label}</dt><dd>{productInfo[code]}</dd></div>)}</dl></section>
            </div>
          </aside>
        </div>
      </section>
    </div>
    <Dialog open={swapTo !== null} title="다른 문구로 바꾸시겠습니까?" description="입력란에서 수정한 내용이 사라지고 새로 선택한 문구가 들어갑니다." onClose={() => setSwapTo(null)}>
      <div className="actions"><Button variant="secondary" onClick={() => setSwapTo(null)}>계속 수정</Button><Button onClick={() => { if (swapTo) put(swapTo); }}>바꾸기</Button></div>
    </Dialog>
    <Dialog open={clearAsk} title="문구 선택을 해제할까요?" description="입력란에서 수정한 내용이 사라집니다." onClose={() => setClearAsk(false)}>
      <div className="actions"><Button variant="secondary" onClick={() => setClearAsk(false)}>계속 수정</Button><Button onClick={clear}>선택 해제</Button></div>
    </Dialog>
    <Dialog open={confirmOpen} title="이 문구로 재심의하시겠습니까?" description={`${review.version + 1}차 심의를 진행하고 새 보고서를 만듭니다.`} onClose={() => { if (!rechecking) setConfirmOpen(false); }}>
      <div className="chat-confirm"><span>부적합 문구</span><p>{review.reviewedText}</p><span>재심의할 문구{edited ? " (직접 수정)" : ""}</span><p className="chat-confirm__new">{copy.trim()}</p></div>
      <div className="actions"><Button variant="secondary" disabled={rechecking} onClick={() => setConfirmOpen(false)}>닫기</Button><Button disabled={rechecking} onClick={() => void recheck()}>{rechecking ? "재심의 요청 중..." : "재심의"}</Button></div>
    </Dialog>
  </>;
}

/** 마지막 글자에 받침이 있으면 "을", 없으면 "를" */
const eulReul = (word: string) => { const code = word.charCodeAt(word.length - 1) - 0xac00; return code >= 0 && code <= 11171 && code % 28 ? "을" : "를"; };
/** 바탕 문구는 말풍선에서 40자까지만 */
const shortCopy = (text: string) => text.length > 40 ? `${text.slice(0, 40)}…` : text;
/** 내 말풍선 문장 (12/24: 구분점 대신 말하듯이). 바탕 문구가 있으면 그 문구를 넣는다.
 *  예: "처음부터 새로 만들어줘, 제조 방식을 강조해줘", "“…”를 바탕으로 만들어줘, 맛을 강조해줘" */
function requestText(emphasis: Emphasis[], baseCopy: string | null, again: boolean) {
  const labels = emphasis.map((item) => emphasisLabel[item]);
  const focus = labels.length ? `${labels.join(", ")}${eulReul(labels[labels.length - 1])} 강조해줘` : "";
  const base = baseCopy ? `“${shortCopy(baseCopy)}”${eulReul(baseCopy.trim())} 바탕으로 만들어줘` : again ? "처음부터 새로 만들어줘" : "";
  return [base, focus].filter(Boolean).join(", ") || "문구를 추천해줘";
}

function restoredTurn(item: RestoredTurn, id: number): Turn {
  const hidden = item.result?.runStatus === "SUCCEEDED" && item.result.reply?.reason === "PRIVACY";
  return {
    id, userText: hidden ? PRIVACY_HIDDEN : requestText(item.request.emphasis, item.request.baseCopy, id > 1),
    baseText: hidden ? null : item.request.baseCopy, request: item.request, status: item.result ? "done" : "running",
    seconds: 0, result: item.result ?? undefined, runId: item.runId, canRecheck: item.canRecheck,
  };
}

function suggestionOf(turn: Turn) { return turn.result?.runStatus === "SUCCEEDED" ? turn.result.suggestion ?? null : null; }


/** 문제 표현만 칠한다. 문구 전체가 잡혔으면 칠하지 않는다 (12/24: 전체가 칠해지면 어디가 문제인지 구분이 안 된다) */
function highlight(text: string, phrases: string[]): ReactNode {
  const phrase = phrases.find((item) => item && text.includes(item) && item.trim() !== text.trim());
  if (!phrase) return text;
  const at = text.indexOf(phrase);
  return <>{text.slice(0, at)}<mark>{phrase}</mark>{text.slice(at + phrase.length)}</>;
}

/** 챗봇 캐릭터(빼꼼) 표정. 12/31: 체크 아이콘 대신 넣음 */
type Mood = "default" | "thinking" | "happy" | "question" | "no";

/** 답변 상태에 맞는 표정. 만드는 중=thinking, 추천 완료=happy, 정보 부족=question, 막힘·추천 불가=no */
function moodOf(turn: Turn, healthFunctional: boolean): Mood {
  if (turn.status === "running") return "thinking";
  const result = turn.result;
  if (!result || result.runStatus === "FAILED") return "default";
  if (result.reply) return "no";
  const suggestion = result.suggestion;
  if (!suggestion) return "default";
  if (suggestion.outcome === "NEEDS_INFO") return "question";
  if (suggestion.outcome === "SUGGESTION_UNSAFE") return "no";
  return suggestion.items.some((item) => !generalFoodClaimReason(item.text, healthFunctional)) ? "happy" : "no";
}

function Assistant({ mood = "default", children }: { mood?: Mood; children: ReactNode }) {
  return <div className="chat__ai"><span className="chat__ai-mark" aria-hidden="true"><img key={mood} src={`/chatbot/peek-${mood}.svg`} alt="" /></span><div className="chat__ai-body">{children}</div></div>;
}
function ErrorText({ id, children }: { id?: string; children: ReactNode }) { return <span id={id} className="chat__error" role="alert"><Icon name="info" size={16} />{children}</span>; }

function EmphasisPicker({ healthFunctional, again, canUseCurrent, onSubmit, onCancel }: { healthFunctional: boolean; again: boolean; canUseCurrent: boolean; onSubmit: (emphasis: Emphasis[], basis: SuggestionBasis, again: boolean) => void; onCancel?: () => void }) {
  const [selected, setSelected] = useState<Emphasis[]>([]);
  const [basis, setBasis] = useState<SuggestionBasis>(canUseCurrent ? "CURRENT_TEXT" : "NEW");
  const used = canUseCurrent ? basis : "NEW";
  const options = (Object.keys(emphasisLabel) as Emphasis[]).filter((item) => healthFunctional || item !== "FUNCTION");
  return <><div className="chat-card chat-picker">
    {again ? <fieldset><legend>추천 기준</legend><div className="chat__chips">
      <button type="button" className="chat-chip" aria-pressed={used === "CURRENT_TEXT"} disabled={!canUseCurrent} onClick={() => setBasis("CURRENT_TEXT")}>재심의할 문구를 바탕으로</button>
      <button type="button" className="chat-chip" aria-pressed={used === "NEW"} onClick={() => setBasis("NEW")}>처음부터 새로</button>
    </div>{!canUseCurrent ? <small>추천 문구를 선택하면 그 문구를 바탕으로 추천받을 수 있습니다.</small> : null}</fieldset> : null}
    <fieldset><legend>강조할 내용 <span className="chat-picker__note">(다중 선택 가능)</span></legend><div className="chat__chips">{options.map((item) => <button type="button" className="chat-chip" key={item} aria-pressed={selected.includes(item)} onClick={() => setSelected((list) => list.includes(item) ? list.filter((value) => value !== item) : [...list, item])}>{emphasisLabel[item]}</button>)}</div></fieldset>
    </div>
    {/* 12/24: 버튼은 상자 밖 아래에. 안내 문장 대신 버튼 이름으로, 아무것도 안 고르면 "선택 없이 추천받기" */}
    <div className="chat-picker__foot"><div className="chat-picker__actions">{onCancel ? <Button variant="secondary" className="button--compact" onClick={onCancel}>취소</Button> : null}<Button className="button--compact" onClick={() => onSubmit(selected, used, again)}>{selected.length ? "문구 추천받기" : "선택 없이 추천받기"}</Button></div></div>
  </>;
}

interface TurnBodyProps { turn: Turn; request: ChatRequest; /** 원래 문구에서 문제가 된 표현 (빼고 만든다고 보여 줌) */ avoided: string[]; active: boolean; picked: Picked | null; healthFunctional: boolean; onPick: (next: Picked) => void; onRetry: (request: ChatRequest) => void; onAgain: () => void }

function TurnBody({ turn, request, avoided, active, picked, healthFunctional, onPick, onRetry, onAgain }: TurnBodyProps) {
  const again = (label: string) => active ? <div className="chat__chips"><button type="button" className="chat-chip chat-chip--small" onClick={onAgain}>{label}</button></div> : null;
  const slots = Math.max(turn.drafts ?? 0, ...Object.keys(turn.checks ?? {}).map(Number));
  if (turn.status === "running") return <div className="chat-card chat-run" role="status">
    <div className="chat-run__head">{/* 12/24: 제목 옆 돌아가는 표시는 뺀다. 아래 단계 목록에 이미 있다 */}<b>문구를 생성하고 있습니다</b><span aria-hidden="true">{turn.seconds}초 경과</span></div>
    <ol className="chat-run__steps">{CHAT_STEPS.map((label, index) => { const step = turn.step ?? 0; const state = index < step ? "done" : index === step ? "now" : "wait"; return <li key={label} data-state={state} aria-current={state === "now" ? "step" : undefined}><span aria-hidden="true">{state === "done" ? <Icon name="check" size={14} strokeWidth={2.4} /> : null}</span>{label}</li>; })}</ol>
    {avoided.length ? <div className="chat-avoid"><span>이 내용은 빼고 만드는 중...</span><ul aria-label="빼고 만드는 표현">{avoided.map((phrase) => <li key={phrase}>{phrase}</li>)}</ul></div> : null}
    {slots ? <ul className="chat-drafts" aria-label="만드는 중인 문구">{Array.from({ length: slots }, (_, index) => { const check = turn.checks?.[index + 1]; return <li key={index} data-check={check?.result ?? "WAIT"}><span className="chat-drafts__tag">{check?.result === "CHECKING" ? <><span className="chat-drafts__spin" aria-hidden="true" />검사 중</> : check?.result === "PASSED" ? <><Icon name="check" size={12} strokeWidth={2.6} />통과</> : check?.result === "EXCLUDED" ? "제외" : "작성 중"}</span><p>{check?.text ?? `문구 ${index + 1}`}</p></li>; })}</ul> : null}
    {slots ? <small className="chat-drafts__note">문구 내용은 검사를 통과한 뒤에 보입니다.</small> : null}
    <p>{turn.seconds >= SLOW_SECONDS ? "평소보다 오래 걸리고 있습니다. " : ""}창을 닫아도 계속 진행됩니다.</p>
  </div>;
  const result = turn.result;
  if (!result) return null;
  if (result.runStatus === "FAILED") return <div className="chat-card chat-card--error" role="alert"><b>{result.error.message}</b><p>기존 심의 결과와 앞에서 추천한 문구는 그대로 유지됩니다.</p>{active && result.error.retryable ? <div><Button className="button--compact" onClick={() => onRetry(request)}>다시 시도</Button></div> : null}</div>;
  if (result.reply) return <><div className="chat-card chat-guard" role="alert"><Icon name="shield" size={20} /><div><b>{guardrailTitle[result.reply.reason]}</b><p>{result.reply.message}</p></div></div>{again("강조할 내용 고르기")}</>;
  const suggestion = result.suggestion;
  if (!suggestion) return null;
  // 12/24: 추가 정보는 받지 않는다. 정보가 부족하면 안내만 보여 준다
  if (suggestion.outcome === "NEEDS_INFO") return <><p><b>{NEEDS_INFO_MESSAGE}</b></p>{again("다른 내용으로 추천받기")}</>;
  if (suggestion.outcome === "SUGGESTION_UNSAFE") return <><p><b>추천할 수 있는 문구를 만들지 못했습니다.</b></p><p>{suggestion.reason}</p><Excluded items={suggestion.excluded} />{again("다른 내용으로 추천받기")}</>;
  const safeItems = suggestion.items.flatMap((item, index) => generalFoodClaimReason(item.text, healthFunctional) ? [] : [{ item, index }]);
  const screened = suggestion.items.flatMap((item) => {
    const reason = generalFoodClaimReason(item.text, healthFunctional);
    return reason ? [{ reason }] : [];
  });
  const excluded = [...suggestion.excluded, ...screened];
  if (!safeItems.length) return <><p><b>추천할 수 있는 문구를 만들지 못했습니다.</b></p><Excluded items={excluded} />{again("다른 내용으로 추천받기")}</>;
  const runId = turn.runId;
  return <><p>추천 문구 {safeItems.length}개입니다. {turn.canRecheck ? "문구를 선택하면 ‘재심의할 문구’에서 수정할 수 있습니다." : "이 추천은 닫혀서 재심의에 쓸 수 없습니다."}</p>
    <div className="chat__options" role="group" aria-label="추천 문구">{safeItems.map(({ item, index }) => <button type="button" className="chat-option" key={item.text} disabled={!turn.canRecheck || !runId} aria-pressed={picked?.turnId === turn.id && picked.index === index} onClick={() => { if (runId) onPick({ turnId: turn.id, index, text: item.text, runId }); }}><span className="chat-option__dot" aria-hidden="true" /><span><strong>{item.text}</strong><small>{item.reason}</small></span></button>)}</div>
    {excluded.length > 0 ? <Excluded items={excluded} /> : null}{again("이어서 추천받기")}</>;
}

function Excluded({ items }: { items: { reason: string }[] }) {
  const counts = new Map<string, number>();
  for (const item of items) {
    const reason = /효능|기능성/.test(item.reason)
      ? "효능으로 읽힐 수 있는 표현이 있어 검증에서 제외했습니다."
      : /부적합|위반 유형/.test(item.reason)
        ? "재심의에서 부적합으로 판정된 표현이 있어 검증에서 제외했습니다."
        : item.reason;
    counts.set(reason, (counts.get(reason) ?? 0) + 1);
  }
  return <div className="chat__excluded"><b>검증에서 제외한 문구 {items.length}개</b><ul>{[...counts].map(([reason, count]) => <li key={reason}>{reason} ({count}개)</li>)}</ul></div>;
}
