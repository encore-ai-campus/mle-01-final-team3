export type ApiErrorKind = "network" | "http" | "invalid-payload" | "unknown";

export interface ApiError {
  kind: ApiErrorKind;
  message: string;
  statusCode?: number;
  details?: unknown;
  code?: string;
  retryable?: boolean;
  requestId?: string;
  fieldErrors?: unknown[];
}

export function createApiError(
  kind: ApiErrorKind,
  message: string,
  details?: unknown,
  statusCode?: number,
): ApiError {
  const metadata = isRecord(details) ? details : {};
  return {
    kind,
    message,
    details,
    statusCode,
    code: typeof metadata.code === "string" ? metadata.code : undefined,
    retryable: typeof metadata.retryable === "boolean" ? metadata.retryable : undefined,
    requestId: typeof metadata.requestId === "string" ? metadata.requestId : undefined,
    fieldErrors: Array.isArray(metadata.fieldErrors) ? metadata.fieldErrors : undefined,
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

export function toApiError(error: unknown): ApiError {
  if (error instanceof Error) {
    return createApiError("unknown", error.message, error);
  }
  // API 클라이언트가 던진 ApiError(일반 객체)는 서버 메시지를 그대로 살린다.
  if (isRecord(error) && typeof error.kind === "string" && typeof error.message === "string") {
    return error as unknown as ApiError;
  }

  return createApiError("unknown", "알 수 없는 API 오류가 발생했습니다.", error);
}

// 가드레일 차단·확인 오류(GUARDRAIL_*)는 코드명 대신 백엔드가 정한 안내 문구만 보여 준다. 정상 문구를 막는 경우도 있어 사용자를 단정하지 않는다
export const isGuardrailCode = (code: string | undefined | null): boolean => Boolean(code?.startsWith("GUARDRAIL_"));
