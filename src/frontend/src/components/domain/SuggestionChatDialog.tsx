import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { CHAT_STEPS, emphasisInfo, emphasisLabel, guardrailTitle, neededInfoField, type ChatRequest, type ChatResult, type Emphasis, type NeededInfo, type ProductInfo, type SuggestionBasis, type SuggestionChatApi } from "../../api/suggestionChat";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

const MESSAGE_MAX = 300;
const COPY_MAX = 2000;
const SLOW_SECONDS = 45;

export interface SuggestionChatReview {
  title: string;
  version: number;
  categoryLabel: string;
  healthFunctional: boolean;
  reviewedText: string;
  findings: { phrase: string; reason: string; basis: string | null }[];
  productInfo: ProductInfo;
}

interface Turn {
  id: number;
  userText: string;
  baseText: string | null;
  request: ChatRequest;
  status: "running" | "done" | "stopped";
  step: number;
  seconds: number;
  result?: ChatResult;
}
interface Picked { turnId: number; index: number; text: string }

export interface SuggestionChatDialogProps {
  open: boolean;
  review: SuggestionChatReview;
  api: SuggestionChatApi;
  onClose: () => void;
  /** 확인창에서 [재심의]를 눌렀을 때만 부른다. 실패하면 예외를 던진다. */
  onRecheck: (input: { text: string; edited: boolean }) => Promise<void>;
  /** 창을 닫아도 보고서에 진행 상태를 보여 주기 위한 알림 */
  onStatusChange?: (status: { running: boolean; hasSuggestion: boolean }) => void;
}

/** 창을 닫아도 대화와 수정 중인 문구가 남도록, 부모는 이 컴포넌트를 없애지 말고 open만 바꾼다. */
export function SuggestionChatDialog({ open, review, api, onClose, onRecheck, onStatusChange }: SuggestionChatDialogProps) {
  const id = useId();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [productInfo, setProductInfo] = useState<ProductInfo>(review.productInfo);
  const [pickerOpen, setPickerOpen] = useState(true);
  const [message, setMessage] = useState("");
  const [picked, setPicked] = useState<Picked | null>(null);
  const [copy, setCopy] = useState("");
  const [swapTo, setSwapTo] = useState<Picked | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [rechecking, setRechecking] = useState(false);
  const [recheckError, setRecheckError] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const nextId = useRef(1);
  const boxRef = useRef<HTMLElement>(null);
  const logRef = useRef<HTMLDivElement>(null);

  const last = turns.at(-1);
  const running = last?.status === "running";
  const hasSuggestion = turns.some((turn) => suggestionOf(turn)?.outcome === "SUGGESTED");
  const edited = picked !== null && copy !== picked.text;
  const copyError = !picked ? null : !copy.trim() ? "재심의할 문구를 입력해 주세요." : copy.length > COPY_MAX ? `${COPY_MAX.toLocaleString("ko-KR")}자까지 입력할 수 있습니다.` : null;
  const messageError = message.length > MESSAGE_MAX ? `${MESSAGE_MAX}자까지 입력할 수 있습니다. (현재 ${message.length}자)` : null;

  useEffect(() => () => controller.current?.abort(), []);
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

  const start = (userText: string, request: ChatRequest, replaceId?: number) => {
    const turnId = nextId.current++;
    const abort = new AbortController();
    controller.current = abort;
    const update = (patch: Partial<Turn>) => setTurns((list) => list.map((turn) => turn.id === turnId ? { ...turn, ...patch } : turn));
    setPickerOpen(false);
    setTurns((list) => [...list.filter((turn) => turn.id !== replaceId), { id: turnId, userText, baseText: request.basis === "CURRENT_TEXT" ? request.baseText : null, request, status: "running", step: 0, seconds: 0 }]);
    api.send(request, { signal: abort.signal, onStep: (step) => { if (!abort.signal.aborted) update({ step }); } }).then((result) => {
      if (abort.signal.aborted) return;
      const rejected = result.runStatus === "SUCCEEDED" && result.reply?.type === "REJECTED";
      if (!rejected) setProductInfo(request.productInfo); // 가드레일이 막은 제품 정보는 남기지 않는다
      const masked = result.runStatus === "SUCCEEDED" ? result.reply?.maskedMessage : undefined;
      update({ status: "done", result, ...(masked ? { userText: masked, request: { ...request, message: masked } } : {}) });
    }, () => {
      if (abort.signal.aborted) return;
      update({ status: "done", result: { runStatus: "FAILED", error: { code: "REQUEST_FAILED", message: "요청을 전송하지 못했습니다.", retryable: true } } });
    });
  };
  const requestWith = (patch: Partial<ChatRequest>): ChatRequest => ({
    message: null, emphasis: [], basis: picked ? "CURRENT_TEXT" : "NEW", baseText: picked && copy.trim() ? copy : null,
    previousTexts: turns.flatMap((turn) => suggestionOf(turn)?.items.map((item) => item.text) ?? []), productInfo, skippedInfo: [], ...patch,
  });
  const stop = () => {
    controller.current?.abort();
    setTurns((list) => list.map((turn) => turn.status === "running" ? { ...turn, status: "stopped" } : turn));
  };
  const sendMessage = (text: string) => {
    const value = text.trim();
    if (!value || value.length > MESSAGE_MAX || running) return;
    start(value, requestWith({ message: value, basis: "NEW", baseText: null }));
    setMessage("");
  };
  const requestEmphasis = (emphasis: Emphasis[], basis: SuggestionBasis, again: boolean) => {
    const focus = emphasis.length > 0 ? `강조할 내용: ${emphasis.map((item) => emphasisLabel[item]).join(", ")}` : "강조할 내용 없이 추천받기";
    const basisText = !again ? "" : basis === "CURRENT_TEXT" ? "재심의할 문구를 바탕으로 · " : "처음부터 새로 · ";
    start(basisText + focus, requestWith({ emphasis, basis, baseText: basis === "CURRENT_TEXT" ? copy : null }));
  };
  const addInfo = (turn: Turn, values: ProductInfo) => {
    const merged = { ...productInfo, ...values };
    start((Object.keys(values) as NeededInfo[]).map((code) => `${neededInfoField[code].label}: ${values[code]}`).join("\n"), { ...turn.request, productInfo: merged });
  };
  const skipInfo = (turn: Turn, codes: NeededInfo[]) => {
    const emphasis = turn.request.emphasis.filter((item) => { const code = emphasisInfo[item]; return !code || !codes.includes(code); });
    start(`${codes.map((code) => neededInfoField[code].label).join(", ")} 내용 빼고 추천받기`, { ...turn.request, emphasis, skippedInfo: [...turn.request.skippedInfo, ...codes] });
  };
  const put = (next: Picked) => { setPicked(next); setCopy(next.text); setSwapTo(null); setRecheckError(null); };
  const pick = (next: Picked) => {
    if (picked?.turnId === next.turnId && picked.index === next.index) return;
    if (edited && copy.trim()) setSwapTo(next); else put(next);
  };
  const recheck = async () => {
    setRechecking(true);
    setRecheckError(null);
    try { await onRecheck({ text: copy.trim(), edited }); setConfirmOpen(false); }
    catch { setRecheckError("재심의를 요청하지 못했습니다. 다시 시도해 주세요."); setConfirmOpen(false); }
    finally { setRechecking(false); }
  };

  if (!open) return null;
  const shownInfo = Object.entries(neededInfoField) as [NeededInfo, { label: string }][];
  return <>
    <div className="dialog-backdrop chat-backdrop">
      <section ref={boxRef} tabIndex={-1} className="chat" role="dialog" aria-modal="true" aria-labelledby={`${id}-title`} onKeyDown={(event) => { if (event.key === "Escape" && !event.nativeEvent.isComposing) onClose(); }}>
        <header className="chat__header"><div><h2 id={`${id}-title`}>AI 추천 문구</h2><p>{review.title} · {review.version}차 심의 부적합</p></div><button type="button" className="chat__close" aria-label="창 닫기" onClick={onClose}><Icon name="close" size={20} /></button></header>
        <div className="chat__body">
          <div className="chat__talk">
            <div className="chat__log" ref={logRef} tabIndex={0} role="log" aria-label="추천 대화">
              <Assistant><p>{review.findings.map((finding) => `‘${finding.phrase}’`).join(", ")} 표현이 문제가 되어 부적합으로 판정되었습니다. 이 표현을 빼고 문구를 추천합니다.</p>
                {turns.length === 0 ? <EmphasisPicker healthFunctional={review.healthFunctional} again={false} canUseCurrent={false} onSubmit={requestEmphasis} /> : null}
              </Assistant>
              {turns.map((turn) => <div className="chat__turn" key={turn.id}>
                <div className="chat__me"><p>{turn.userText}</p>{turn.baseText && suggestionOf(turn) ? <small>바탕 문구: {turn.baseText}</small> : null}</div>
                <Assistant><TurnBody turn={turn} active={turn === last} picked={picked} onPick={pick} onStop={stop}
                  onRetry={() => start(turn.userText, turn.request, turn.id)} onAgain={() => setPickerOpen(true)}
                  onInfo={(values) => addInfo(turn, values)} onSkip={(codes) => skipInfo(turn, codes)} /></Assistant>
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
              <div className="chat__edit-head"><label htmlFor={`${id}-copy`}>재심의할 문구</label>{edited && picked ? <button type="button" className="chat__link" onClick={() => put(picked)}>추천 문구로 되돌리기</button> : null}</div>
              <textarea id={`${id}-copy`} rows={4} value={copy} disabled={!picked} aria-invalid={!!copyError} aria-describedby={`${id}-copy-hint`} placeholder={picked ? "광고 문구를 입력해 주세요." : "추천 문구를 선택하면 여기에서 수정할 수 있습니다."} onChange={(event) => { setCopy(event.target.value); setRecheckError(null); }} />
              <div className="chat__edit-foot" id={`${id}-copy-hint`}>{copyError ? <ErrorText>{copyError}</ErrorText> : <span>{!picked ? "" : edited ? "직접 수정한 문구입니다." : "문구를 직접 수정할 수 있습니다."}</span>}{picked ? <span>{copy.length.toLocaleString("ko-KR")} / {COPY_MAX.toLocaleString("ko-KR")}자</span> : null}</div>
              <Button disabled={!picked || !!copyError || running} onClick={() => setConfirmOpen(true)}>이 문구로 재심의</Button>
              {recheckError ? <ErrorText>{recheckError}</ErrorText> : <small>적합 여부는 재심의에서 확인합니다.</small>}
            </section>
            <div className="chat__facts">
              <section><h3>판정 결과</h3><p><span className="chat__verdict">{review.version}차 부적합</span></p></section>
              <section><h3>검토한 광고 문구</h3><p className="chat__quote">{highlight(review.reviewedText, review.findings.map((finding) => finding.phrase))}</p></section>
              <section><h3>위반 사유</h3>{review.findings.map((finding) => <p key={finding.phrase}>{finding.reason}</p>)}</section>
              <section><h3>법령 근거</h3>{[...new Set(review.findings.flatMap((finding) => finding.basis ? [finding.basis] : []))].map((basis) => <p key={basis}>{basis}</p>)}</section>
              <section><h3>제품 정보</h3><dl><div><dt>제품 유형</dt><dd>{review.categoryLabel}</dd></div>{shownInfo.filter(([code]) => productInfo[code]).map(([code, field]) => <div key={code}><dt>{field.label}</dt><dd>{productInfo[code]}</dd></div>)}</dl></section>
            </div>
          </aside>
        </div>
      </section>
    </div>
    <Dialog open={swapTo !== null} title="다른 문구로 바꾸시겠습니까?" description="입력란에서 수정한 내용이 사라지고 새로 선택한 문구가 들어갑니다." onClose={() => setSwapTo(null)}>
      <div className="actions"><Button variant="secondary" onClick={() => setSwapTo(null)}>계속 수정</Button><Button onClick={() => { if (swapTo) put(swapTo); }}>바꾸기</Button></div>
    </Dialog>
    <Dialog open={confirmOpen} title="이 문구로 재심의하시겠습니까?" description={`${review.version + 1}차 심의를 진행하고 새 보고서를 만듭니다.`} onClose={() => { if (!rechecking) setConfirmOpen(false); }}>
      <div className="chat-confirm"><span>부적합 문구</span><p>{review.reviewedText}</p><span>재심의할 문구{edited ? " · 직접 수정" : ""}</span><p className="chat-confirm__new">{copy.trim()}</p></div>
      <div className="actions"><Button variant="secondary" disabled={rechecking} onClick={() => setConfirmOpen(false)}>닫기</Button><Button disabled={rechecking} onClick={() => void recheck()}>{rechecking ? "재심의 요청 중..." : "재심의"}</Button></div>
    </Dialog>
  </>;
}

function suggestionOf(turn: Turn) { return turn.result?.runStatus === "SUCCEEDED" ? turn.result.suggestion ?? null : null; }

/** 한글을 조합하는 중에 누른 Enter는 전송으로 처리하지 않는다 (마지막 글자가 한 번 더 전송되는 문제 방지). */
function keepComposing(event: KeyboardEvent<HTMLInputElement>) { if (event.key === "Enter" && event.nativeEvent.isComposing) event.preventDefault(); }

function highlight(text: string, phrases: string[]): ReactNode {
  const phrase = phrases.find((item) => item && text.includes(item));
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
  return <div className="chat-card chat-picker">
    {again ? <fieldset><legend>추천 기준</legend><div className="chat__chips">
      <button type="button" className="chat-chip" aria-pressed={used === "CURRENT_TEXT"} disabled={!canUseCurrent} onClick={() => setBasis("CURRENT_TEXT")}>재심의할 문구를 바탕으로</button>
      <button type="button" className="chat-chip" aria-pressed={used === "NEW"} onClick={() => setBasis("NEW")}>처음부터 새로</button>
    </div>{!canUseCurrent ? <small>추천 문구를 선택하면 그 문구를 바탕으로 추천받을 수 있습니다.</small> : null}</fieldset> : null}
    <fieldset><legend>강조할 내용</legend><small>여러 개를 고를 수 있습니다.</small><div className="chat__chips">{options.map((item) => <button type="button" className="chat-chip" key={item} aria-pressed={selected.includes(item)} onClick={() => setSelected((list) => list.includes(item) ? list.filter((value) => value !== item) : [...list, item])}>{emphasisLabel[item]}</button>)}</div></fieldset>
    <div className="chat-picker__foot"><small>{again ? "앞에서 추천한 문구와 겹치지 않게 추천합니다." : "고르지 않아도 추천받을 수 있습니다."}</small><div>{onCancel ? <Button variant="secondary" className="button--compact" onClick={onCancel}>취소</Button> : null}<Button className="button--compact" onClick={() => onSubmit(selected, used, again)}>문구 추천받기</Button></div></div>
  </div>;
}

interface TurnBodyProps { turn: Turn; active: boolean; picked: Picked | null; onPick: (next: Picked) => void; onStop: () => void; onRetry: () => void; onAgain: () => void; onInfo: (values: ProductInfo) => void; onSkip: (codes: NeededInfo[]) => void }

function TurnBody({ turn, active, picked, onPick, onStop, onRetry, onAgain, onInfo, onSkip }: TurnBodyProps) {
  const again = (label: string) => active ? <div className="chat__chips"><button type="button" className="chat-chip chat-chip--small" onClick={onAgain}>{label}</button></div> : null;
  if (turn.status === "running") return <div className="chat-card chat-run" role="status">
    <div className="chat-run__head"><b>요청을 처리하고 있습니다</b><span aria-hidden="true">{turn.seconds}초 경과</span></div>
    <ol>{CHAT_STEPS.map((label, index) => <li key={label} data-state={index < turn.step ? "done" : index === turn.step ? "now" : "wait"}><span aria-hidden="true">{index < turn.step ? <Icon name="check" size={14} strokeWidth={2.4} /> : null}</span>{label}</li>)}</ol>
    {turn.seconds >= SLOW_SECONDS ? <p>평소보다 오래 걸리고 있습니다. 창을 닫아도 계속 진행됩니다.</p> : null}
    <div><Button variant="secondary" className="button--compact" onClick={onStop}>중지</Button></div>
  </div>;
  if (turn.status === "stopped") return <><p>요청을 중지했습니다. 심의 결과는 그대로 유지됩니다.</p>{active ? <div className="chat__chips"><button type="button" className="chat-chip chat-chip--small" onClick={onRetry}>같은 내용으로 다시 요청</button><button type="button" className="chat-chip chat-chip--small" onClick={onAgain}>강조할 내용 고르기</button></div> : null}</>;
  const result = turn.result;
  if (!result) return null;
  if (result.runStatus === "FAILED") return <div className="chat-card chat-card--error" role="alert"><b>{result.error.message}</b><p>기존 심의 결과와 앞에서 추천한 문구는 그대로 유지됩니다.</p>{active && result.error.retryable ? <div><Button className="button--compact" onClick={onRetry}>다시 시도</Button></div> : null}</div>;
  const guardTitle = result.reply?.reason ? guardrailTitle[result.reply.reason] : undefined;
  if (result.reply && guardTitle) return <><div className="chat-card chat-guard" role="alert"><Icon name="shield" size={20} /><div><b>{guardTitle}</b><p>{result.reply.message}</p></div></div>{again("강조할 내용 고르기")}</>;
  if (result.reply) return <><p className="chat__answer">{result.reply.message}</p>{again(result.reply.type === "REJECTED" ? "강조할 내용 고르기" : "이 표현을 빼고 추천받기")}</>;
  const suggestion = result.suggestion;
  if (!suggestion) return null;
  if (suggestion.outcome === "NEEDS_INFO") return <NeededInfoForm codes={suggestion.neededInfo ?? []} rationale={suggestion.rationale} active={active} onInfo={onInfo} onSkip={onSkip} />;
  if (suggestion.outcome === "SUGGESTION_UNSAFE") return <><p><b>추천할 수 있는 문구를 만들지 못했습니다.</b></p><p>{suggestion.rationale}</p><Excluded items={suggestion.excluded} />{again("다른 내용으로 추천받기")}</>;
  return <><p>추천 문구 {suggestion.items.length}개입니다. 문구를 선택하면 ‘재심의할 문구’에서 수정할 수 있습니다.</p>
    <div className="chat__options" role="group" aria-label="추천 문구">{suggestion.items.map((item, index) => <button type="button" className="chat-option" key={item.text} aria-pressed={picked?.turnId === turn.id && picked.index === index} onClick={() => onPick({ turnId: turn.id, index, text: item.text })}><span className="chat-option__dot" aria-hidden="true" /><span><strong>{item.text}</strong><small>{item.rationale}</small></span></button>)}</div>
    {suggestion.excluded.length > 0 ? <Excluded items={suggestion.excluded} /> : null}{again("이어서 추천받기")}</>;
}

function Excluded({ items }: { items: { reason: string }[] }) {
  const counts = new Map<string, number>();
  for (const item of items) counts.set(item.reason, (counts.get(item.reason) ?? 0) + 1);
  return <div className="chat__excluded"><b>검증에서 제외한 문구 {items.length}개</b><ul>{[...counts].map(([reason, count]) => <li key={reason}>{reason} ({count}개)</li>)}</ul></div>;
}

function NeededInfoForm({ codes, rationale, active, onInfo, onSkip }: { codes: NeededInfo[]; rationale?: string | null; active: boolean; onInfo: (values: ProductInfo) => void; onSkip: (codes: NeededInfo[]) => void }) {
  const id = useId();
  const [values, setValues] = useState<ProductInfo>({});
  const [checked, setChecked] = useState(false);
  const submit = () => {
    setChecked(true);
    if (codes.some((code) => !values[code]?.trim())) return;
    onInfo(Object.fromEntries(codes.map((code) => [code, values[code]!.trim()])));
  };
  return <><p>{rationale ?? "제품 정보가 더 필요합니다."}</p>{active ? <form className="chat-card chat-info" noValidate onSubmit={(event) => { event.preventDefault(); submit(); }}>
    {codes.map((code) => { const field = neededInfoField[code]; const error = checked && !values[code]?.trim(); return <div className="chat-info__field" key={code}><label htmlFor={`${id}-${code}`}>{field.label}</label><input id={`${id}-${code}`} value={values[code] ?? ""} maxLength={200} placeholder={field.placeholder} aria-invalid={error} aria-describedby={error ? `${id}-${code}-error` : undefined} onKeyDown={keepComposing} onChange={(event) => setValues((current) => ({ ...current, [code]: event.target.value }))} />{error ? <ErrorText id={`${id}-${code}-error`}>{field.empty}</ErrorText> : null}</div>; })}
    <div className="chat-info__actions"><Button type="submit" className="button--compact">입력하고 추천받기</Button><Button type="button" variant="secondary" className="button--compact" onClick={() => onSkip(codes)}>이 내용 빼고 추천받기</Button></div>
    <small>제품 라벨에 표시된 내용과 같은지 확인해 주세요. 입력한 내용이 사실과 다르면 재심의 결과가 달라질 수 있습니다.</small>
  </form> : <small>필요한 정보: {codes.map((code) => neededInfoField[code].label).join(", ")}</small>}</>;
}
