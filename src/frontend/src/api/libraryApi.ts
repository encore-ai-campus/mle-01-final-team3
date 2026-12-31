import { createApiError } from "./errors";
import type { RestClient } from "./restClient";

/** 자료실 API (법무만). 백엔드: src/backend/app/library/router.py(법령), rules.py(사례·사내 규칙) */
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

export type RuleCategory = "HEALTH_FUNCTIONAL_FOOD" | "GENERAL_FOOD" | "CHILDREN_PREFERRED_FOOD";
/** MAKING 만드는 중 · FAILED 만들지 못함 · DRAFT 승인 대기 · ACTIVE 사용 중 · OFF 미사용 */
export type RuleStatus = "MAKING" | "FAILED" | "DRAFT" | "ACTIVE" | "OFF";
/** 법무가 의견을 보낸 보고서 1건 */
export interface LegalCase {
  submissionId: string;
  title: string;
  productCategory: RuleCategory;
  decision: "SUITABLE" | "UNSUITABLE";
  reviewedText: string;
  /** AI가 짚은 문구 */
  adTexts: string[];
  opinion: string | null;
  reviewer: { userId: string; name: string } | null;
  decidedAt: string | null;
}
export interface CaseListItem extends LegalCase { rules: { ruleId: string; code: string | null; status: RuleStatus; /** 만드는 중이면 null */ rule: string | null }[] }
export interface CaseQuery { q?: string; category?: RuleCategory; linked?: "NONE" | "LINKED"; days?: number }
export interface CaseList { items: CaseListItem[]; total: number }

/** 법무가 고칠 수 있는 규칙 내용 */
export interface RuleContent { rule: string; productCategory: RuleCategory | null; phrases: string[]; lawRefs: string[] }
export interface CompanyRule extends Omit<RuleContent, "rule"> {
  ruleId: string;
  status: RuleStatus;
  /** 승인하면 붙는 번호 (R-1) */
  code: string | null;
  rule: string | null;
  reason: string | null;
  createdAt: string;
  approvedAt: string | null;
}
export interface RuleListItem extends CompanyRule { caseTitles: string[]; hitCount: number }
export interface RuleList { drafts: RuleListItem[]; rules: RuleListItem[] }
/** 사용 중인 규칙 (마케팅도 읽음). 근거 사례·걸린 보고서·초안은 법무 전용이라 없다 */
export type RuleInUse = Pick<CompanyRule, "ruleId" | "code" | "rule" | "productCategory" | "phrases" | "lawRefs" | "reason" | "approvedAt">;
export interface RuleHit { submissionId: string; title: string; matchedTexts: string[]; legalStatus: "PENDING" | "IN_REVIEW" | "OPINION_SENT"; opinion: string | null; sentAt: string; decidedAt: string | null }
export interface RuleDetail extends CompanyRule { approvedBy: { userId: string; name: string } | null; cases: LegalCase[]; hits: { total: number; items: RuleHit[] } }

export interface LibraryApi {
  /** q가 비면 조·별표만(childCount 포함). offset부터 30건씩 */
  searchLaws(q: string, kind?: LawKind, offset?: number): Promise<LawSearchResult>;
  /** 조를 펼칠 때: 같은 조·별표의 항·호·목 (문서 안 순서) */
  getLawChildren(provisionId: string): Promise<LawRow[]>;
  getLaw(provisionId: string): Promise<LawDetail>;
  /** "법령 이름 + 조문 번호"로 조문 ID를 찾는다. 없으면 404 */
  findLaw(ref: string): Promise<string>;

  /** 사례 모아보기. offset부터 20건씩 */
  listCases(query: CaseQuery, offset?: number): Promise<CaseList>;
  listRules(): Promise<RuleList>;
  /** 사용 중인 규칙만, 번호 순 (마케팅·법무) */
  listRulesInUse(): Promise<RuleInUse[]>;
  getRule(ruleId: string): Promise<RuleDetail>;
  /** [다시 만들기]. 바로 MAKING으로 돌아오고 뒤에서 만든다 */
  retryDraft(ruleId: string): Promise<CompanyRule>;
  approveRule(ruleId: string, content: RuleContent): Promise<CompanyRule>;
  editRule(ruleId: string, content: RuleContent): Promise<CompanyRule>;
  dropDraft(ruleId: string, reason?: string): Promise<void>;
  setRuleEnabled(ruleId: string, enabled: boolean): Promise<CompanyRule>;
}

/** 화면용 조문 번호: "제3조제1항제1호 가목" → "제3조 제1항 제1호 가목" (저장값은 검색 때문에 붙여 둔다) */
export function spacedRef(ref: string): string {
  return ref.replace(/(?<=\S)(?=제\d)/g, " "); // 앞 번호와 겹치지 않게 자리만 찾아 띄운다
}

export const lawKindLabel: Record<LawKind, string> = { LAW: "법률", DECREE: "시행령", RULE: "시행규칙", NOTICE: "고시" };

export const ruleCategoryLabel: Record<RuleCategory, string> = { GENERAL_FOOD: "일반식품", HEALTH_FUNCTIONAL_FOOD: "건강기능식품", CHILDREN_PREFERRED_FOOD: "어린이기호식품" };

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
  async findLaw(ref: string) {
    return (await this.get<{ provisionId: string }>(`library/laws/find?${new URLSearchParams({ ref })}`, (v) => typeof v.provisionId === "string")).provisionId;
  }

  private async send<T>(method: "POST" | "PATCH", path: string, body: Record<string, unknown> | undefined, check: (value: Record<string, unknown>) => boolean): Promise<T> {
    return expect<T>((await this.client.request<unknown>(path, { method, body })).data, check);
  }
  private rulePath = (ruleId: string, action = "") => `library/rules/${encodeURIComponent(ruleId)}${action}`;

  listCases(query: CaseQuery, offset?: number) {
    const params = new URLSearchParams();
    if (query.q) params.set("q", query.q);
    if (query.category) params.set("category", query.category);
    if (query.linked) params.set("linked", query.linked);
    if (query.days) params.set("days", String(query.days));
    if (offset) params.set("offset", String(offset));
    return this.get<CaseList>(`library/cases?${params}`, (v) => Array.isArray(v.items) && typeof v.total === "number");
  }
  listRules() { return this.get<RuleList>("library/rules", (v) => Array.isArray(v.drafts) && Array.isArray(v.rules)); }
  async listRulesInUse() { return (await this.get<{ rules: RuleInUse[] }>("library/rules-in-use", (v) => Array.isArray(v.rules))).rules; }
  getRule(ruleId: string) { return this.get<RuleDetail>(this.rulePath(ruleId), (v) => isRule(v) && Array.isArray(v.cases) && isRecord(v.hits)); }
  retryDraft(ruleId: string) { return this.send<CompanyRule>("POST", this.rulePath(ruleId, "/retry"), undefined, isRule); }
  approveRule(ruleId: string, content: RuleContent) { return this.send<CompanyRule>("POST", this.rulePath(ruleId, "/approve"), { ...content }, isRule); }
  editRule(ruleId: string, content: RuleContent) { return this.send<CompanyRule>("PATCH", this.rulePath(ruleId), { ...content }, isRule); }
  async dropDraft(ruleId: string, reason?: string) { await this.client.request<unknown>(this.rulePath(ruleId, "/drop"), { method: "POST", body: { reason: reason ?? null } }); }
  setRuleEnabled(ruleId: string, enabled: boolean) { return this.send<CompanyRule>("POST", this.rulePath(ruleId, "/enabled"), { enabled }, isRule); }
}

function isRule(value: Record<string, unknown>): boolean {
  return typeof value.ruleId === "string" && typeof value.status === "string" && Array.isArray(value.phrases) && Array.isArray(value.lawRefs);
}
function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function expect<T>(value: unknown, check: (value: Record<string, unknown>) => boolean): T {
  if (!isRecord(value) || !check(value)) throw createApiError("invalid-payload", "자료실 응답 형식이 올바르지 않습니다.", value);
  return value as T;
}
