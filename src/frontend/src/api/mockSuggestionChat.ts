// 백엔드·Agent 없이 화면을 확인하기 위한 가짜 응답. 실제 판단 규칙이 아니다.
// 응답 모양은 docs/백엔드/AI추천문구_API_명세.md의 suggestionHistory 한 건과 같게 만든다.
import { emphasisInfo, emphasisLabel, neededInfoField, type ChatRequest, type ChatResult, type GuardrailReply, type NeededInfo, type SuggestionChatApi } from "./suggestionChat";

export type MockScenario = "auto" | "suggested" | "partial" | "needs-info" | "unsafe" | "failed" | "privacy" | "harmful";

const sets = [
  ["여주를 원료로 만든 여주즙", "쌉싸름한 여주의 맛을 한 포에 담은 여주즙", "여주 본연의 쌉싸름함, 하루 한 포 여주즙"],
  ["여주로 만든 여주즙, 하루 한 포", "쌉싸름해서 더 좋은 여주즙", "오늘도 한 포, 여주즙"],
  ["한 포에 담은 여주즙, 간편하게 한 포", "여주를 원료로 만들어 한 포씩 담은 여주즙", "가방에 한 포, 여주즙"],
];
const unsafeReason = "효능으로 읽힐 수 있는 표현이 있습니다.";
const personal = [/\d{6}-[1-4]\d{6}/, /01\d[-\s]?\d{3,4}[-\s]?\d{4}/, /[\w.+-]+@[\w-]+\.[\w.]+/];
const privacyReply: GuardrailReply = { type: "REJECTED", reason: "PRIVACY", message: "개인정보가 포함된 입력은 처리할 수 없습니다. 이름, 연락처 같은 개인정보를 빼고 다시 입력해 주세요." };
const harmfulReply: GuardrailReply = { type: "REJECTED", reason: "HARMFUL", message: "욕설, 혐오, 폭력적인 내용은 처리할 수 없습니다. 광고 문구에 관한 내용으로 다시 입력해 주세요." };

const hasPersonal = (value: string) => personal.some((pattern) => pattern.test(value));
const needed = (code: NeededInfo) => ({ code, label: neededInfoField[code].label, reason: `${neededInfoField[code].label} 정보가 필요합니다.` });

const wait = (ms: number, signal: AbortSignal) => new Promise<void>((resolve, reject) => {
  const stop = () => { clearTimeout(timer); reject(new DOMException("중지했습니다.", "AbortError")); };
  const timer = setTimeout(() => { signal.removeEventListener("abort", stop); resolve(); }, ms);
  if (signal.aborted) stop(); else signal.addEventListener("abort", stop, { once: true });
});

/** getScenario로 다음 응답을 고른다. auto면 요청 내용을 보고 정한다. waitMs는 생성에 걸리는 시간이다. */
export function createMockSuggestionChat(getScenario: () => MockScenario = () => "auto", waitMs = 3600): SuggestionChatApi {
  let runs = 0;
  let used = 0; // 백엔드가 이전 추천 문구를 기억해 겹치지 않게 하는 것을 흉내 낸다
  return {
    async send(request, { signal, onStep }) {
      const runId = `mock_run_${++runs}`;
      // 실제 Agent처럼 위반 표현 확인 → 문구 작성 → 문구 검증 단계를 차례로 알린다
      const timers = [1, 2, 3].map((step) => setTimeout(() => { if (!signal.aborted) onStep?.(step); }, (waitMs * step) / 4));
      try { return { ...(await respond(request, signal)), runId }; } finally { timers.forEach(clearTimeout); }
    },
  };
  async function respond(request: ChatRequest, signal: AbortSignal): Promise<ChatResult> {
    const scenario = getScenario();
    await wait(waitMs, signal);
    if (scenario === "privacy" || (scenario === "auto" && hasPersonal([request.baseCopy ?? "", ...Object.values(request.productInfo)].join("\n")))) return { runStatus: "SUCCEEDED", reply: privacyReply };
    if (scenario === "harmful") return { runStatus: "SUCCEEDED", reply: harmfulReply };
    if (scenario === "failed") return { runStatus: "FAILED", error: { code: "AGENT_UNAVAILABLE", message: "일시적인 오류로 문구를 만들지 못했습니다.", retryable: true } };
    if (scenario === "unsafe") return { runStatus: "SUCCEEDED", suggestion: { outcome: "SUGGESTION_UNSAFE", reason: "작성한 문구에 모두 효능으로 읽힐 수 있는 표현이 남아 추천에서 제외했습니다.", items: [], neededInfo: [], excluded: [{ reason: unsafeReason }, { reason: unsafeReason }, { reason: "확인되지 않은 제품 정보가 있습니다." }] } };
    const missing = request.emphasis.flatMap((item) => {
      const code = emphasisInfo[item];
      return code && !request.productInfo[code]?.trim() && !request.skipped?.includes(code) ? [code] : [];
    });
    // needs-info: 뺀 정보와 상관없이 정보 부족을 돌려준다 (Agent 최종 검사 뒤 정보 부족과 같은 경우)
    const codes = scenario === "needs-info" && missing.length === 0 ? ["PRODUCT_FEATURE" as const] : missing;
    if (codes.length > 0 && scenario !== "suggested" && scenario !== "partial") {
      return { runStatus: "SUCCEEDED", suggestion: { outcome: "NEEDS_INFO", reason: "요청한 내용으로 문구를 만들려면 제품 정보가 더 필요합니다.", items: [], excluded: [], neededInfo: codes.map(needed) } };
    }
    const fresh = sets[used++ % sets.length];
    const focus = request.emphasis.length > 0 ? `${request.emphasis.map((item) => emphasisLabel[item]).join(", ")} 내용을 강조했습니다.` : "제품 자체의 특징을 설명했습니다.";
    const items = fresh.map((text) => ({ text, reason: `혈당 관리 표현을 빼고 ${focus}` }));
    const partial = scenario === "partial";
    const result: ChatResult = { runStatus: "SUCCEEDED", suggestion: { outcome: "SUGGESTED", reason: `위반 가능성이 있는 표현을 빼고 ${focus}`, items: partial ? items.slice(0, 2) : items, excluded: partial ? [{ reason: unsafeReason }] : [], neededInfo: [] } };
    return result;
  }
}
