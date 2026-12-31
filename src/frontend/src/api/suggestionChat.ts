// AI 추천 문구 창이 주고받는 형식.
// 결과 모양은 docs/백엔드/AI추천문구_API_명세.md와 scripts/chatbot_agent_schema.py를 따른다.
// 채팅 메시지를 보내는 API는 이번 범위에 없다. 입력칸만 두고 화면에서 안내한다.

export type NeededInfo = "MAIN_INGREDIENT" | "APPROVED_FUNCTION" | "PRODUCT_FEATURE" | "INTAKE_METHOD" | "ORIGIN_MANUFACTURING";
export type Emphasis = "INGREDIENT" | "TASTE" | "INTAKE" | "MANUFACTURING" | "FEATURE" | "FUNCTION";
export type SuggestionBasis = "CURRENT_TEXT" | "NEW";
export type ProductInfo = Partial<Record<NeededInfo, string>>;

export interface SuggestionItem { text: string; reason: string }
export interface NeededInfoItem { code: NeededInfo; label: string; reason: string }

export interface SuggestionResult {
  outcome: "SUGGESTED" | "NEEDS_INFO" | "SUGGESTION_UNSAFE";
  reason: string;
  /** SUGGESTED일 때 1~3개, 나머지는 빈 목록 */
  items: SuggestionItem[];
  excluded: { reason: string }[];
  /** NEEDS_INFO일 때만 채워진다 */
  neededInfo: NeededInfoItem[];
}

/** 가드레일이 거절한 이유. 시스템 오류가 아니므로 runStatus는 SUCCEEDED로 온다. */
export type RejectReason = "PRIVACY" | "HARMFUL";
export interface GuardrailReply { type: "REJECTED"; reason: RejectReason; message: string }

export type ChatResult = (
  | { runStatus: "SUCCEEDED"; suggestion: SuggestionResult; reply?: null }
  | { runStatus: "SUCCEEDED"; suggestion?: null; reply: GuardrailReply }
  | { runStatus: "FAILED"; error: { code: string; message: string; retryable: boolean } }
) & {
  /** 추천 실행 번호. 이 결과의 문구로 재심의할 때 쓴다. 요청 자체가 실패하면 없다. */
  runId?: string;
};

/** 화면 → 추천 요청. 이전 추천 문구는 백엔드가 붙이므로 보내지 않는다. */
export interface ChatRequest {
  emphasis: Emphasis[];
  /** 바탕 문구. 처음부터 새로 추천받으면 null */
  baseCopy: string | null;
  productInfo: ProductInfo;
  /** [이 내용 빼고 추천받기]로 뺀 정보. Agent는 이 정보에 기대는 주장을 빼고 만든다. */
  skipped?: NeededInfo[];
}

/** 추천 진행 단계. 0은 접수 직후, 1~3은 Agent가 보내는 SUGGEST_* 기록 */
export const CHAT_STEPS = ["요청 내용 확인", "위반 표현 확인", "문구 작성", "작성한 문구 검증"] as const;
export const SUGGEST_STEP_INDEX: Record<string, number> = { SUGGEST_ANALYZING: 1, SUGGEST_WRITING: 2, SUGGEST_CHECKING: 3 };

export interface ChatSendOptions {
  signal: AbortSignal;
  /** 진행 단계가 바뀔 때 CHAT_STEPS의 번호로 알린다 (뒤로 가지 않음) */
  onStep?: (step: number) => void;
  /** 추천 모델이 몇 개째 문구를 만들고 있는지 (SSE). 검증 전 문구의 내용은 받지 않는다 */
  onDraft?: (count: number) => void;
  /** 문구 하나를 검사할 때마다: 검사 중 → 통과·제외 */
  onCheck?: (check: DraftCheck) => void;
}

export type DraftCheckResult = "CHECKING" | "PASSED" | "EXCLUDED";
/** text는 검사를 통과한 문구에만 있다 */
export interface DraftCheck { current: number; text?: string; result: DraftCheckResult }

export interface SuggestionChatApi {
  send(request: ChatRequest, options: ChatSendOptions): Promise<ChatResult>;
  /** 새로고침 전에 보낸 추천이 아직 실행 중이면 끝날 때까지 기다려 결과를 받는다. */
  resume?(runId: string, options: ChatSendOptions): Promise<ChatResult>;
}

/** 새로고침 전에 받은 추천 기록 한 건. result가 null이면 아직 실행 중이다. */
export interface RestoredTurn {
  runId: string;
  request: ChatRequest;
  result: ChatResult | null;
  canRecheck: boolean;
}

export const BASE_COPY_MAX = 2000;
export const PRODUCT_INFO_MAX = 500;

export const guardrailTitle: Record<RejectReason, string> = {
  PRIVACY: "개인정보가 포함되어 있습니다", HARMFUL: "부적절한 내용이 포함되어 있습니다",
};

/** 화면에 보이는 이름이자 백엔드에 보내는 값(emphasisPoints) */
export const emphasisLabel: Record<Emphasis, string> = {
  INGREDIENT: "원재료", TASTE: "맛", INTAKE: "섭취 편의", MANUFACTURING: "제조 방식", FEATURE: "제품 특징", FUNCTION: "인정 기능성",
};

/** 강조할 내용을 쓰려면 필요한 제품 정보. 맛은 따로 묻지 않는다. */
export const emphasisInfo: Partial<Record<Emphasis, NeededInfo>> = {
  INGREDIENT: "MAIN_INGREDIENT", INTAKE: "INTAKE_METHOD", MANUFACTURING: "ORIGIN_MANUFACTURING", FEATURE: "PRODUCT_FEATURE", FUNCTION: "APPROVED_FUNCTION",
};

export const neededInfoField: Record<NeededInfo, { label: string; placeholder: string; empty: string }> = {
  MAIN_INGREDIENT: { label: "원재료", placeholder: "예: 여주 추출액 100%", empty: "원재료를 입력해 주세요." },
  APPROVED_FUNCTION: { label: "인정받은 기능성 내용", placeholder: "제품에 표시된 내용을 그대로 입력해 주세요.", empty: "인정받은 기능성 내용을 입력해 주세요." },
  PRODUCT_FEATURE: { label: "제품 특징", placeholder: "예: 물을 넣지 않고 착즙", empty: "제품 특징을 입력해 주세요." },
  INTAKE_METHOD: { label: "섭취 방법", placeholder: "예: 하루 한 포, 물 없이 그대로 섭취", empty: "섭취 방법을 입력해 주세요." },
  ORIGIN_MANUFACTURING: { label: "원산지·제조", placeholder: "예: 여주(국내산), 국내 제조", empty: "원산지·제조 정보를 입력해 주세요." },
};

/** 입력된 제품 정보와 처음 제출한 주원료에 없는 정보 코드. Agent는 이 정보가 필요한 주장을 쓰지 않는다 */
export function missingInfo(productInfo: ProductInfo, mainIngredients: string[] = []): NeededInfo[] {
  return (Object.keys(neededInfoField) as NeededInfo[]).filter((code) => {
    if (productInfo[code]?.trim()) return false;
    return !(code === "MAIN_INGREDIENT" && mainIngredients.some((item) => item.trim()));
  });
}
