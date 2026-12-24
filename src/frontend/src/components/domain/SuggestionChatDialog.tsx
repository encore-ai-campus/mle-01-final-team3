import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { BASE_COPY_MAX, CHAT_NOT_SUPPORTED, CHAT_STEPS, PRODUCT_INFO_MAX, emphasisInfo, emphasisLabel, guardrailTitle, neededInfoField, type ChatRequest, type ChatResult, type Emphasis, type NeededInfo, type NeededInfoItem, type ProductInfo, type RestoredTurn, type SuggestionBasis, type SuggestionChatApi } from "../../api/suggestionChat";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { generalFoodClaimReason } from "../../utils/candidateSafety";

const MESSAGE_MAX = 300;
const COPY_MAX = BASE_COPY_MAX;
const SLOW_SECONDS = 45;
const PRIVACY_HIDDEN = "개인정보가 포함된 입력이라 표시하지 않습니다.";

export interface SuggestionChatReview {
  title: string;
  version: number;
  categoryLabel: string;
  healthFunctional: boolean;
  reviewedText: string;
  findings: { phrase: string; reason: string; basis: string | null }[];
  productInfo: ProductInfo;
  /** 처음 제출한 주원료. 보완한 주원료가 없을 때 제품 정보에 보여 준다. */
  mainIngredients?: string[];
}

interface Turn {
  id: number;
  userText: string;
  baseText: string | null;
  /** 채팅 입력칸에서 보낸 메시지면 null. 서버로 보내지 않고 화면이 안내만 한다. */
  request: ChatRequest | null;
  status: "running" | "done";
  seconds: number;
  /** 진행 단계 (CHAT_STEPS 번호) */
  step?: number;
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
  const nextId = useRef(1);
  const [turns, setTurns] = useState<Turn[]>(() => (history ?? []).map((item) => restoredTurn(item, nextId.current++)));
  const [productInfo, setProductInfo] = useState<ProductInfo>(review.productInfo);
  // 뺀 정보는 다음 추천에도 이어 간다. 새로고침하면 마지막 추천 기록에서 되살린다
  const [skipped, setSkipped] = useState<NeededInfo[]>(() => history?.at(-1)?.request.skipped ?? []);
  const [pickerOpen, setPickerOpen] = useState(() => !history?.length);
  const [message, setMessage] = useState("");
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
  const messageError = message.length > MESSAGE_MAX ? `${MESSAGE_MAX}자까지 입력할 수 있습니다. (현재 ${message.length}자)` : null;

  useEffect(() => () => controller.current?.abort(), []);
  // 새로고침 전에 보낸 추천이 아직 실행 중이면 이어서 기다린다
  useEffect(() => {
    const pending = turns.find((turn) => turn.status === "running" && turn.runId);
    if (!pending?.runId || !api.resume || controller.current) return;
    const abort = new AbortController();
    controller.current = abort;
    finish(pending.id, pending.request!, api.resume(pending.runId, { signal: abort.signal, onStep: stepOf(pending.id, abort) }), abort);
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
  function finish(turnId: number, request: ChatRequest, work: Promise<ChatResult>, abort: AbortController) {
    const update = (patch: Partial<Turn>) => setTurns((list) => list.map((turn) => turn.id === turnId ? { ...turn, ...patch } : turn));
    work.then((result) => {
      if (abort.signal.aborted) return;
      // 실행이 성공한 제품 정보만 남긴다. 가드레일이 막았거나 실패한 요청의 정보는 백엔드도 저장하지 않는다.
      if (result.runStatus === "SUCCEEDED" && !result.reply) { setProductInfo(request.productInfo); setSkipped(request.skipped ?? []); }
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
    finish(turnId, request, api.send(request, { signal: abort.signal, onStep: stepOf(turnId, abort) }), abort);
  };
  const sendMessage = (text: string) => {
    const value = text.trim();
    if (!value || value.length > MESSAGE_MAX || running) return;
    setTurns((list) => [...list, { id: nextId.current++, userText: value, baseText: null, request: null, status: "done", seconds: 0, canRecheck: false }]);
    setMessage("");
  };
  const requestEmphasis = (emphasis: Emphasis[], basis: SuggestionBasis, again: boolean) => {
    // 강조할 내용으로 다시 고른 정보는 뺀 정보에서 지운다
    const chosen = emphasis.flatMap((item) => emphasisInfo[item] ?? []);
    start(requestText(emphasis, basis === "CURRENT_TEXT" ? copy.trim() : null, again), { emphasis, baseCopy: basis === "CURRENT_TEXT" ? copy.trim() : null, productInfo, skipped: skipped.filter((code) => !chosen.includes(code)) });
  };
  const addInfo = (request: ChatRequest, values: ProductInfo) => {
    const merged = { ...productInfo, ...values };
    const codes = Object.keys(values) as NeededInfo[];
    start(codes.map((code) => `${neededInfoField[code].label}: ${values[code]}`).join("\n"), { ...request, productInfo: merged, skipped: (request.skipped ?? []).filter((code) => !codes.includes(code)) });
  };
  /** [이 내용 빼고 추천받기]: 명세대로 해당 항목을 강조할 내용에서 빼고, skippedInfo에 넣어 다시 요청한다.
   *  광고 원문에서 나온 주장(예: 국산)은 강조할 내용에 없으므로 skippedInfo가 있어야 Agent가 빼고 만든다. */
  const skipInfo = (request: ChatRequest, codes: NeededInfo[]) => {
    const emphasis = request.emphasis.filter((item) => { const code = emphasisInfo[item]; return !code || !codes.includes(code); });
    start(`${codes.map((code) => neededInfoField[code].label).join(", ")} 내용 빼고 추천받기`, { ...request, emphasis, skipped: [...new Set([...(request.skipped ?? []), ...codes])] });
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
                <Assistant>{turn.request ? <TurnBody turn={turn} request={turn.request} active={turn === last} picked={picked} healthFunctional={review.healthFunctional} onPick={pick}
                  onRetry={(request) => start(turn.userText, request, turn.id)} onAgain={() => setPickerOpen(true)}
                  onInfo={(request, values) => addInfo(request, values)} onSkip={(request, codes) => skipInfo(request, codes)} /> : <p className="chat__answer">{CHAT_NOT_SUPPORTED}</p>}</Assistant>
              </div>)}
              {turns.length > 0 && pickerOpen && !running ? <Assistant><EmphasisPicker healthFunctional={review.healthFunctional} again canUseCurrent={picked !== null && !copyError} onSubmit={requestEmphasis} onCancel={() => setPickerOpen(false)} /></Assistant> : null}
            </div>
            <form className="chat__compose" onSubmit={(event) => { event.preventDefault(); sendMessage(message); }}>
              <div className={`chat__input${messageError ? " chat__input--error" : ""}${running ? " chat__input--off" : ""}`}>
                <input value={message} onChange={(event) => setMessage(event.target.value)} disabled={running} aria-label="메시지 입력" aria-invalid={!!messageError} aria-describedby={messageError ? `${id}-message-error` : undefined}
                  placeholder={running ? "답변을 만드는 동안에는 입력할 수 없습니다." : "심의 결과에 관해 궁금한 점을 입력해 주세요."} onKeyDown={keepComposing} />
                <button type="submit" aria-label="보내기" disabled={running || !message.trim() || !!messageError}><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6" /></svg></button>
              </div>
              {messageError ? <ErrorText id={`${id}-message-error`}>{messageError}</ErrorText> : null}
            </form>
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
              <section><h3>제품 정보</h3><dl><div><dt>제품 유형</dt><dd>{review.categoryLabel}</dd></div>{!productInfo.MAIN_INGREDIENT && review.mainIngredients?.length ? <div><dt>주원료</dt><dd>{review.mainIngredients.join(", ")}</dd></div> : null}{shownInfo.filter(([code]) => productInfo[code]).map(([code, field]) => <div key={code}><dt>{field.label}</dt><dd>{productInfo[code]}</dd></div>)}</dl></section>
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

/** 한글을 조합하는 중에 누른 Enter는 전송으로 처리하지 않는다 (마지막 글자가 한 번 더 전송되는 문제 방지). */
function keepComposing(event: KeyboardEvent<HTMLInputElement>) { if (event.key === "Enter" && event.nativeEvent.isComposing) event.preventDefault(); }

/** 문제 표현만 칠한다. 문구 전체가 잡혔으면 칠하지 않는다 (12/24: 전체가 칠해지면 어디가 문제인지 구분이 안 된다) */
function highlight(text: string, phrases: string[]): ReactNode {
  const phrase = phrases.find((item) => item && text.includes(item) && item.trim() !== text.trim());
  if (!phrase) return text;
  const at = text.indexOf(phrase);
  return <>{text.slice(0, at)}<mark>{phrase}</mark>{text.slice(at + phrase.length)}</>;
}

function Assistant({ children }: { children: ReactNode }) {
  return <div className="chat__ai"><span className="chat__ai-mark" aria-hidden="true"><Icon name="check" size={16} /></span><div className="chat__ai-body">{children}</div></div>;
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

interface TurnBodyProps { turn: Turn; request: ChatRequest; active: boolean; picked: Picked | null; healthFunctional: boolean; onPick: (next: Picked) => void; onRetry: (request: ChatRequest) => void; onAgain: () => void; onInfo: (request: ChatRequest, values: ProductInfo) => void; onSkip: (request: ChatRequest, codes: NeededInfo[]) => void }

function TurnBody({ turn, request, active, picked, healthFunctional, onPick, onRetry, onAgain, onInfo, onSkip }: TurnBodyProps) {
  const again = (label: string) => active ? <div className="chat__chips"><button type="button" className="chat-chip chat-chip--small" onClick={onAgain}>{label}</button></div> : null;
  if (turn.status === "running") return <div className="chat-card chat-run" role="status">
    <div className="chat-run__head">{/* 12/24: 제목 옆 돌아가는 표시는 뺀다. 아래 단계 목록에 이미 있다 */}<b>문구를 생성하고 있습니다</b><span aria-hidden="true">{turn.seconds}초 경과</span></div>
    <ol className="chat-run__steps">{CHAT_STEPS.map((label, index) => { const step = turn.step ?? 0; const state = index < step ? "done" : index === step ? "now" : "wait"; return <li key={label} data-state={state} aria-current={state === "now" ? "step" : undefined}><span aria-hidden="true">{state === "done" ? <Icon name="check" size={14} strokeWidth={2.4} /> : null}</span>{label}</li>; })}</ol>
    <p>{turn.seconds >= SLOW_SECONDS ? "평소보다 오래 걸리고 있습니다. " : ""}창을 닫아도 계속 진행됩니다.</p>
  </div>;
  const result = turn.result;
  if (!result) return null;
  if (result.runStatus === "FAILED") return <div className="chat-card chat-card--error" role="alert"><b>{result.error.message}</b><p>기존 심의 결과와 앞에서 추천한 문구는 그대로 유지됩니다.</p>{active && result.error.retryable ? <div><Button className="button--compact" onClick={() => onRetry(request)}>다시 시도</Button></div> : null}</div>;
  if (result.reply) return <><div className="chat-card chat-guard" role="alert"><Icon name="shield" size={20} /><div><b>{guardrailTitle[result.reply.reason]}</b><p>{result.reply.message}</p></div></div>{again("강조할 내용 고르기")}</>;
  const suggestion = result.suggestion;
  if (!suggestion) return null;
  if (suggestion.outcome === "NEEDS_INFO") return <NeededInfoForm needed={suggestion.neededInfo} reason={suggestion.reason} active={active} onInfo={(values) => onInfo(request, values)} onSkip={(codes) => onSkip(request, codes)} />;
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

function NeededInfoForm({ needed, reason, active, onInfo, onSkip }: { needed: NeededInfoItem[]; reason: string; active: boolean; onInfo: (values: ProductInfo) => void; onSkip: (codes: NeededInfo[]) => void }) {
  const id = useId();
  const codes = needed.map((item) => item.code);
  const [values, setValues] = useState<ProductInfo>({});
  const [checked, setChecked] = useState(false);
  const submit = () => {
    setChecked(true);
    if (codes.some((code) => !values[code]?.trim())) return;
    onInfo(Object.fromEntries(codes.map((code) => [code, values[code]!.trim()])));
  };
  return <><p>{reason || "제품 정보가 더 필요합니다."}</p>{active ? <form className="chat-card chat-info" noValidate onSubmit={(event) => { event.preventDefault(); submit(); }}>
    {needed.map(({ code, label, reason: why }) => { const field = neededInfoField[code]; const error = checked && !values[code]?.trim(); return <div className="chat-info__field" key={code}><label htmlFor={`${id}-${code}`}>{label || field.label}</label>{why ? <small id={`${id}-${code}-why`}>{why}</small> : null}<input id={`${id}-${code}`} value={values[code] ?? ""} maxLength={PRODUCT_INFO_MAX} placeholder={field.placeholder} aria-invalid={error} aria-describedby={[why ? `${id}-${code}-why` : "", error ? `${id}-${code}-error` : ""].filter(Boolean).join(" ") || undefined} onKeyDown={keepComposing} onChange={(event) => setValues((current) => ({ ...current, [code]: event.target.value }))} />{error ? <ErrorText id={`${id}-${code}-error`}>{field.empty}</ErrorText> : null}</div>; })}
    <div className="chat-info__actions"><Button type="submit" className="button--compact">입력하고 추천받기</Button><Button type="button" variant="secondary" className="button--compact" onClick={() => onSkip(codes)}>이 내용 빼고 추천받기</Button></div>
    <small>제품 라벨에 표시된 내용과 같은지 확인해 주세요. 입력한 내용이 사실과 다르면 재심의 결과가 달라질 수 있습니다.</small>
  </form> : <small>필요한 정보: {needed.map((item) => item.label || neededInfoField[item.code].label).join(", ")}</small>}</>;
}
