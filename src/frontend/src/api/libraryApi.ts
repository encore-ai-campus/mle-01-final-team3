import { createApiError } from "./errors";
import type { RestClient } from "./restClient";

/** 자료실 API (법무만). 지금은 법령 원문 검색만. 백엔드: src/backend/app/library/router.py */
export type LawKind = "LAW" | "DECREE" | "RULE" | "NOTICE";
export interface LawProvision {
  provisionId: string;
  documentId: string;
  docTitle: string;
  docKind: LawKind;
  ref: string;
  heading: string;
  text: string;
  depth: number;
}
export interface LawSearchResult { items: LawProvision[]; total: number }
export interface LawTocItem { provisionId: string; ref: string; heading: string }
export interface LawDetail { provision: LawProvision; group: LawProvision[]; toc: LawTocItem[] }

export interface LibraryApi {
  searchLaws(q: string, kind?: LawKind): Promise<LawSearchResult>;
  getLaw(provisionId: string): Promise<LawDetail>;
}

export const lawKindLabel: Record<LawKind, string> = { LAW: "법률", DECREE: "시행령", RULE: "시행규칙", NOTICE: "고시" };

export class RestLibraryApi implements LibraryApi {
  constructor(private readonly client: RestClient) {}

  private async get<T>(path: string, check: (value: Record<string, unknown>) => boolean): Promise<T> {
    return expect<T>((await this.client.request<unknown>(path)).data, check);
  }

  searchLaws(q: string, kind?: LawKind) {
    const params = new URLSearchParams({ q });
    if (kind) params.set("kind", kind);
    return this.get<LawSearchResult>(`library/laws?${params}`, (v) => Array.isArray(v.items) && typeof v.total === "number");
  }
  getLaw(provisionId: string) {
    return this.get<LawDetail>(`library/laws/${encodeURIComponent(provisionId)}`, (v) => isRecord(v.provision) && Array.isArray(v.group) && Array.isArray(v.toc));
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function expect<T>(value: unknown, check: (value: Record<string, unknown>) => boolean): T {
  if (!isRecord(value) || !check(value)) throw createApiError("invalid-payload", "자료실 응답 형식이 올바르지 않습니다.", value);
  return value as T;
}
