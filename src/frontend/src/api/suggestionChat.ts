// AI 추천 문구 창(선택 + 자유 채팅)이 주고받는 형식.
// suggestion 안쪽은 12/17 팀 합의 초안을 따른다. "임시"라고 적은 필드는 아직 합의 전이다.

export type NeededInfo = "MAIN_INGREDIENT" | "APPROVED_FUNCTION" | "PRODUCT_FEATURE" | "INTAKE_METHOD" | "ORIGIN_MANUFACTURING";
export type Emphasis = "INGREDIENT" | "TASTE" | "INTAKE" | "MANUFACTURING" | "FEATURE" | "FUNCTION";
export type SuggestionBasis = "CURRENT_TEXT" | "NEW";
export type ProductInfo = Partial<Record<NeededInfo, string>>;

export interface SuggestionItem { text: string; rationale: string }

export interface SuggestionResult {
  outcome: "SUGGESTED" | "NEEDS_INFO" | "SUGGESTION_UNSAFE";
  rationale?: string | null;
  items: SuggestionItem[];
  excluded: { reason: string }[];
  neededInfo?: NeededInfo[];
}

/** 임시: 거절한 이유. 개인정보·유해·보안은 가드레일 안내 카드로, 나머지는 일반 답변으로 보여 준다. */
export type RejectReason = "PRIVACY" | "HARMFUL" | "SECURITY" | "NOT_ALLOWED" | "OFF_TOPIC";

/** 임시: 위반 사유 설명이나 거절처럼 추천 문구가 없는 답변. 합의 초안에는 담을 자리가 없다. */
export interface ChatReply {
  type: "ANSWER" | "REJECTED";
  message: string;
  /** REJECTED일 때만 */
  reason?: RejectReason;
  /** 개인정보를 가린 사용자 메시지. 있으면 화면의 원래 메시지를 이것으로 바꾼다. */
  maskedMessage?: string;
}

export type ChatResult =
  | { runStatus: "SUCCEEDED"; suggestion: SuggestionResult; reply?: null }
  | { runStatus: "SUCCEEDED"; suggestion?: null; reply: ChatReply }
  | { runStatus: "FAILED"; error: { code: string; message: string; retryable: boolean } };

/** 임시: 화면 → 백엔드 요청. */
export interface ChatRequest {
  /** 채팅 메시지. 추천 문구를 만들거나 바꾸지 않으며, 답은 reply로만 온다. */
  message: string | null;
  emphasis: Emphasis[];
  basis: SuggestionBasis;
  baseText: string | null;
  previousTexts: string[];
  productInfo: ProductInfo;
  /** [이 내용 빼고 추천받기]로 뺀 정보. 다시 묻지 않는다. */
  skippedInfo: NeededInfo[];
}

export const CHAT_STEPS = ["요청 내용 확인", "위반 표현 확인", "문구 작성", "작성한 문구 검증"] as const;

export interface SuggestionChatApi {
  send(request: ChatRequest, options: { signal: AbortSignal; onStep: (step: number) => void }): Promise<ChatResult>;
}

export const guardrailTitle: Partial<Record<RejectReason, string>> = {
  PRIVACY: "개인정보가 포함되어 있습니다", HARMFUL: "부적절한 내용이 포함되어 있습니다", SECURITY: "보안 정보는 제공하지 않습니다",
};

export const emphasisLabel: Record<Emphasis, string> = {
  INGREDIENT: "원재료", TASTE: "맛", INTAKE: "섭취 편의", MANUFACTURING: "제조 방식", FEATURE: "제품 특징", FUNCTION: "인정 기능성",
};

/** 강조할 내용을 쓰려면 필요한 제품 정보. 맛은 따로 묻지 않는다. */
export const emphasisInfo: Partial<Record<Emphasis, NeededInfo>> = {
  INGREDIENT: "MAIN_INGREDIENT", INTAKE: "INTAKE_METHOD", MANUFACTURING: "ORIGIN_MANUFACTURING", FEATURE: "PRODUCT_FEATURE", FUNCTION: "APPROVED_FUNCTION",
};

export const neededInfoField: Record<NeededInfo, { label: string; placeholder: string; empty: string }> = {
  MAIN_INGREDIENT: { label: "주원료", placeholder: "예: 여주 추출액 100%", empty: "주원료를 입력해 주세요." },
  APPROVED_FUNCTION: { label: "인정받은 기능성 내용", placeholder: "제품에 표시된 내용을 그대로 입력해 주세요.", empty: "인정받은 기능성 내용을 입력해 주세요." },
  PRODUCT_FEATURE: { label: "제품 특징", placeholder: "예: 물을 넣지 않고 착즙", empty: "제품 특징을 입력해 주세요." },
  INTAKE_METHOD: { label: "섭취 방법", placeholder: "예: 하루 한 포, 물 없이 그대로 섭취", empty: "섭취 방법을 입력해 주세요." },
  ORIGIN_MANUFACTURING: { label: "원산지·제조", placeholder: "예: 여주(국내산), 국내 제조", empty: "원산지·제조 정보를 입력해 주세요." },
};
