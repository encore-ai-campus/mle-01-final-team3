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
  /** 같은 조·별표면 같은 값 */
  groupId: string;
  /** 검색어 없이 조만 볼 때: 그 조 아래 항·호·목 수 (펼치기 화살표용) */
  childCount?: number;
}
export interface LawSearchResult { items: LawProvision[]; total: number }
/** 원문 팝업용 문서 한 줄. groupId가 같은 줄 = 같은 조·별표 */
export interface LawRow { provisionId: string; ref: string; heading: string; text: string; depth: number; groupId: string }
/** 고른 조문과 그 법령 문서 전체 (문서 안 순서). 목차·같은 조 묶음은 화면이 rows로 만든다 */
export interface LawDetail { provision: LawProvision; rows: LawRow[] }

export interface LibraryApi {
  /** q가 비면 조·별표만(childCount 포함). offset부터 30건씩 */
  searchLaws(q: string, kind?: LawKind, offset?: number): Promise<LawSearchResult>;
  /** 조를 펼칠 때: 같은 조·별표의 항·호·목 (문서 안 순서) */
  getLawChildren(provisionId: string): Promise<LawRow[]>;
  getLaw(provisionId: string): Promise<LawDetail>;
}

/** 화면용 조문 번호: "제3조제1항제1호 가목" → "제3조 제1항 제1호 가목" (저장값은 검색 때문에 붙여 둔다) */
export function spacedRef(ref: string): string {
  return ref.replace(/(?<=\S)(?=제\d)/g, " "); // 앞 번호와 겹치지 않게 자리만 찾아 띄운다
}

export const lawKindLabel: Record<LawKind, string> = { LAW: "법률", DECREE: "시행령", RULE: "시행규칙", NOTICE: "고시" };

export class RestLibraryApi implements LibraryApi {
  constructor(private readonly client: RestClient) {}

  private async get<T>(path: string, check: (value: Record<string, unknown>) => boolean): Promise<T> {
    return expect<T>((await this.client.request<unknown>(path)).data, check);
  }

  searchLaws(q: string, kind?: LawKind, offset?: number) {
    const params = new URLSearchParams({ q });
    if (kind) params.set("kind", kind);
    if (offset) params.set("offset", String(offset));
    return this.get<LawSearchResult>(`library/laws?${params}`, (v) => Array.isArray(v.items) && typeof v.total === "number");
  }
  async getLawChildren(provisionId: string) {
    return (await this.get<{ items: LawRow[] }>(`library/laws/${encodeURIComponent(provisionId)}/children`, (v) => Array.isArray(v.items))).items;
  }
  getLaw(provisionId: string) {
    return this.get<LawDetail>(`library/laws/${encodeURIComponent(provisionId)}`, (v) => isRecord(v.provision) && Array.isArray(v.rows));
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function expect<T>(value: unknown, check: (value: Record<string, unknown>) => boolean): T {
  if (!isRecord(value) || !check(value)) throw createApiError("invalid-payload", "자료실 응답 형식이 올바르지 않습니다.", value);
  return value as T;
}
