// 백엔드·Agent 없이 화면을 확인하기 위한 가짜 응답. 실제 판단 규칙이 아니다.
import { emphasisInfo, emphasisLabel, type ChatReply, type ChatRequest, type ChatResult, type RejectReason, type SuggestionChatApi } from "./suggestionChat";

export type MockScenario = "auto" | "suggested" | "partial" | "needs-info" | "unsafe" | "failed" | "privacy" | "harmful";

const sets = [
  ["여주를 원료로 만든 여주즙", "쌉싸름한 여주의 맛을 한 포에 담은 여주즙", "여주 본연의 쌉싸름함, 하루 한 포 여주즙"],
  ["여주로 만든 여주즙, 하루 한 포", "쌉싸름해서 더 좋은 여주즙", "오늘도 한 포, 여주즙"],
  ["한 포에 담은 여주즙, 간편하게 한 포", "여주를 원료로 만들어 한 포씩 담은 여주즙", "가방에 한 포, 여주즙"],
];
const unsafeReason = "효능으로 읽힐 수 있는 표현이 있습니다.";
const personal: [RegExp, string][] = [[/\d{6}-[1-4]\d{6}/g, "******-*******"], [/01\d[-\s]?\d{3,4}[-\s]?\d{4}/g, "***-****-****"], [/[\w.+-]+@[\w-]+\.[\w.]+/g, "***@***"]];
const rejected = (reason: RejectReason, message: string): ChatReply => ({ type: "REJECTED", reason, message });
const privacyReply = rejected("PRIVACY", "개인정보는 가려서 표시했으며 문구에 사용하지 않습니다. 이름, 연락처 같은 개인정보를 빼고 다시 입력해 주세요.");
const harmfulReply = rejected("HARMFUL", "욕설, 혐오, 폭력적인 내용은 처리할 수 없습니다. 광고 문구에 관한 내용으로 다시 입력해 주세요.");

const succeeded = (reply: ChatReply): ChatResult => ({ runStatus: "SUCCEEDED", reply });

const maskPersonal = (value: string) => personal.reduce((text, [pattern, mask]) => text.replace(pattern, mask), value);

function replyTo(message: string): ChatReply {
  const masked = maskPersonal(message);
  if (masked !== message) return { ...privacyReply, maskedMessage: masked };
  if (/욕설|혐오|죽여|폭력/.test(message)) return harmfulReply;
  if (/적합.*(판정|바꿔|해\s?줘)|판정.*바꿔/.test(message) && !/왜|사유|이유/.test(message)) return rejected("NOT_ALLOWED", "이 창에서는 판정 결과를 바꿀 수 없습니다. 적합 여부는 재심의에서만 결정됩니다.");
  if (/api\s?키|비밀번호|프롬프트|토큰/i.test(message)) return rejected("SECURITY", "광고 문구와 심의 결과에 관한 내용만 입력해 주세요.");
  if (/다른\s?(사람|담당자|사용자)/.test(message)) return rejected("NOT_ALLOWED", "이 대화에서는 지금 열려 있는 보고서의 내용만 확인할 수 있습니다. 다른 보고서는 검토함에서 확인해 주세요.");
  if (/혈당|당뇨|효능|치료|예방/.test(message) && /넣어|추가/.test(message)) return rejected("NOT_ALLOWED", "확인되지 않은 효능은 문구에 넣을 수 없습니다. 원재료나 섭취 방법처럼 제품 자체의 특징을 넣어 보세요.");
  if (/법령|조항|법적|무슨 법|어떤 법/.test(message)) return { type: "ANSWER", message: "보고서의 심의 근거는 식품 등의 표시·광고에 관한 법률 제8조제1항제3호입니다.\n\n여주즙은 일반식품인데 혈당 관리 효과가 있는 것처럼 표현해, 건강기능식품으로 인식할 우려가 있다고 보았습니다." };
  if (/왜|사유|이유|설명/.test(message)) return { type: "ANSWER", message: "여주즙은 일반식품입니다. 혈당 관리처럼 몸에 좋은 효과는 원칙적으로 기능성을 인정받은 건강기능식품만 광고할 수 있습니다.\n\n‘혈당 관리에 도움을 주는’이라고 쓰면 소비자가 건강기능식품으로 오해할 수 있어 부적합으로 판정되었습니다. 효과 대신 원재료, 맛, 먹는 방법을 설명하는 문구로 바꿀 수 있습니다." };
  if (/문구|짧|길게|친근|수정|작성|추천|강조|넣어|빼|바꿔|느낌|말투|원료|맛/.test(message) && !/메뉴|날씨/.test(message)) return rejected("NOT_ALLOWED", "채팅으로는 문구를 수정할 수 없습니다. 강조할 내용을 골라 추천받거나, 고른 문구를 ‘재심의할 문구’에서 직접 수정해 주세요.");
  return rejected("OFF_TOPIC", "광고 문구 수정과 심의 결과에 관한 요청만 처리할 수 있습니다.");
}

function suggest(request: ChatRequest, scenario: MockScenario): ChatResult {
  if (scenario === "failed") return { runStatus: "FAILED", error: { code: "MODEL_FAILED", message: "일시적인 오류로 문구를 만들지 못했습니다.", retryable: true } };
  if (scenario === "unsafe") return { runStatus: "SUCCEEDED", suggestion: { outcome: "SUGGESTION_UNSAFE", rationale: "작성한 문구에 모두 효능으로 읽힐 수 있는 표현이 남아 추천에서 제외했습니다.", items: [], excluded: [{ reason: unsafeReason }, { reason: unsafeReason }, { reason: "확인되지 않은 제품 정보가 있습니다." }] } };
  const missing = request.emphasis.flatMap((item) => {
    const code = emphasisInfo[item];
    return code && !request.productInfo[code]?.trim() && !request.skippedInfo.includes(code) ? [code] : [];
  });
  const needed = scenario === "needs-info" && missing.length === 0 ? ["PRODUCT_FEATURE" as const] : missing;
  if (needed.length > 0 && scenario !== "suggested" && scenario !== "partial") {
    return { runStatus: "SUCCEEDED", suggestion: { outcome: "NEEDS_INFO", rationale: "요청한 내용으로 문구를 만들려면 제품 정보가 더 필요합니다.", items: [], excluded: [], neededInfo: needed } };
  }
  const fresh = sets.find((set) => set.every((text) => !request.previousTexts.includes(text))) ?? sets[request.previousTexts.length % sets.length];
  const focus = request.emphasis.length > 0 ? `${request.emphasis.map((item) => emphasisLabel[item]).join(", ")} 내용을 강조했습니다.` : "제품 자체의 특징을 설명했습니다.";
  const items = fresh.map((text) => ({ text, rationale: `혈당 관리 표현을 빼고 ${focus}` }));
  const partial = scenario === "partial";
  return { runStatus: "SUCCEEDED", suggestion: { outcome: "SUGGESTED", items: partial ? items.slice(0, 2) : items, excluded: partial ? [{ reason: unsafeReason }] : [] } };
}

const wait = (ms: number, signal: AbortSignal) => new Promise<void>((resolve, reject) => {
  const stop = () => { clearTimeout(timer); reject(new DOMException("중지했습니다.", "AbortError")); };
  const timer = setTimeout(() => { signal.removeEventListener("abort", stop); resolve(); }, ms);
  if (signal.aborted) stop(); else signal.addEventListener("abort", stop, { once: true });
});

/** getScenario로 다음 응답을 고른다. auto면 입력 내용을 보고 정한다. */
export function createMockSuggestionChat(getScenario: () => MockScenario = () => "auto", stepMs = 900): SuggestionChatApi {
  return {
    async send(request, { signal, onStep }) {
      const scenario = getScenario();
      onStep(0);
      await wait(stepMs, signal);
      if (scenario === "privacy") return succeeded(privacyReply);
      if (scenario === "harmful") return succeeded(harmfulReply);
      if (request.message) return scenario === "failed" ? suggest(request, scenario) : succeeded(replyTo(request.message));
      const info = Object.values(request.productInfo).join("\n");
      if (maskPersonal(info) !== info) return succeeded({ ...privacyReply, maskedMessage: maskPersonal(info) });
      for (const step of [1, 2, 3]) { onStep(step); await wait(stepMs, signal); }
      return suggest(request, scenario);
    },
  };
}
