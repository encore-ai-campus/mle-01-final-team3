import { createApiError } from "./errors";
import type { RestClient } from "./restClient";

/** 자료실 API (법무만). 백엔드: src/backend/app/library/router.py */
export type LawKind = "LAW" | "DECREE" | "RULE" | "NOTICE";
export type BundleStatus = "DRAFTING" | "REGISTERED";
export type RuleResult = "NEEDS_FIX" | "UNSUITABLE";
export interface UserRef { userId: string; name: string }
export interface RuleRef { bundleId: string; title: string; status: BundleStatus }
export interface LawProvision {
  provisionId: string;
  documentId: string;
  docTitle: string;
  docKind: LawKind;
  ref: string;
  heading: string;
  text: string;
  depth: number;
  rules: RuleRef[];
}
export interface LawSearchResult { items: LawProvision[]; total: number }
export interface LawTocItem { provisionId: string; ref: string; heading: string }
export interface LawDetail { provision: LawProvision; group: LawProvision[]; toc: LawTocItem[] }
export interface LibraryCase { submissionId: string; title: string; text: string; productCategory: string; sentAt: string; flagMessages: string[] }
export interface SavedProvision { provisionId: string; docTitle: string; docKind?: LawKind; ref: string; text?: string }
export interface BundleSummary {
  bundleId: string;
  name: string;
  note: string | null;
  status: BundleStatus;
  caseCount: number;
  title: string;
  result: RuleResult | null;
  provisions: SavedProvision[];
  inTraining: boolean;
  createdBy: UserRef | null;
  createdAt: string;
  registeredBy: UserRef | null;
  registeredAt: string | null;
}
export interface BundleEvent { action: string; detail: string | null; actor: UserRef | null; occurredAt: string }
export interface BundleDetail extends BundleSummary {
  expression: string | null;
  meaning: string | null;
  reason: string | null;
  interpretation: string | null;
  cases: LibraryCase[];
  events: BundleEvent[];
}
export interface RuleList { items: BundleSummary[]; trainingCount: number }
export interface BundleDraft { expression?: string; meaning?: string; reason?: string; result?: RuleResult | null; provisionIds?: string[]; inTraining?: boolean }
export interface NewBundle { name: string; note?: string; submissionIds: string[] }

export interface LibraryApi {
  searchLaws(q: string, kind?: LawKind): Promise<LawSearchResult>;
  getLaw(provisionId: string): Promise<LawDetail>;
  listCases(q?: string): Promise<LibraryCase[]>;
  listBundles(query?: { q?: string; status?: BundleStatus }): Promise<BundleSummary[]>;
  createBundle(input: NewBundle): Promise<BundleDetail>;
  getBundle(bundleId: string): Promise<BundleDetail>;
  saveBundle(bundleId: string, draft: BundleDraft): Promise<BundleDetail>;
  addCases(bundleId: string, submissionIds: string[]): Promise<BundleDetail>;
  removeCase(bundleId: string, submissionId: string): Promise<BundleDetail>;
  addProvision(bundleId: string, provisionId: string): Promise<BundleDetail>;
  registerBundle(bundleId: string, draft: BundleDraft): Promise<BundleDetail>;
  listRules(): Promise<RuleList>;
  setTraining(bundleId: string, inTraining: boolean): Promise<BundleDetail>;
  downloadTraining(): Promise<Blob>;
}

export const lawKindLabel: Record<LawKind, string> = { LAW: "법률", DECREE: "시행령", RULE: "시행규칙", NOTICE: "고시" };
export const resultLabel: Record<RuleResult, string> = { NEEDS_FIX: "보완 필요", UNSUITABLE: "부적합" };

export class RestLibraryApi implements LibraryApi {
  constructor(private readonly client: RestClient) {}

  private async get<T>(path: string, check: (value: Record<string, unknown>) => boolean): Promise<T> {
    return expect<T>((await this.client.request<unknown>(path)).data, check);
  }

  private async send(path: string, method: "POST" | "PATCH" | "DELETE", body?: Record<string, unknown>): Promise<BundleDetail> {
    return expect<BundleDetail>((await this.client.request<unknown>(path, { method, body })).data, isBundle);
  }

  searchLaws(q: string, kind?: LawKind) {
    const params = new URLSearchParams({ q });
    if (kind) params.set("kind", kind);
    return this.get<LawSearchResult>(`library/laws?${params}`, (v) => Array.isArray(v.items) && typeof v.total === "number");
  }
  getLaw(provisionId: string) {
    return this.get<LawDetail>(`library/laws/${encodeURIComponent(provisionId)}`, (v) => isRecord(v.provision) && Array.isArray(v.group) && Array.isArray(v.toc));
  }
  async listCases(q?: string) {
    const suffix = q ? `?${new URLSearchParams({ q })}` : "";
    return (await this.get<{ items: LibraryCase[] }>(`library/cases${suffix}`, hasItems)).items;
  }
  async listBundles(query: { q?: string; status?: BundleStatus } = {}) {
    const params = new URLSearchParams();
    if (query.q) params.set("q", query.q);
    if (query.status) params.set("status", query.status);
    return (await this.get<{ items: BundleSummary[] }>(`library/bundles${params.size ? `?${params}` : ""}`, hasItems)).items;
  }
  createBundle(input: NewBundle) { return this.send("library/bundles", "POST", { ...input }); }
  getBundle(bundleId: string) { return this.get<BundleDetail>(`library/bundles/${encodeURIComponent(bundleId)}`, isBundle); }
  saveBundle(bundleId: string, draft: BundleDraft) { return this.send(`library/bundles/${encodeURIComponent(bundleId)}`, "PATCH", { ...draft }); }
  addCases(bundleId: string, submissionIds: string[]) { return this.send(`library/bundles/${encodeURIComponent(bundleId)}/cases`, "POST", { submissionIds }); }
  removeCase(bundleId: string, submissionId: string) { return this.send(`library/bundles/${encodeURIComponent(bundleId)}/cases/${encodeURIComponent(submissionId)}`, "DELETE"); }
  addProvision(bundleId: string, provisionId: string) { return this.send(`library/bundles/${encodeURIComponent(bundleId)}/provisions`, "POST", { provisionId }); }
  registerBundle(bundleId: string, draft: BundleDraft) { return this.send(`library/bundles/${encodeURIComponent(bundleId)}/register`, "POST", { ...draft }); }
  listRules() { return this.get<RuleList>("library/rules", (v) => Array.isArray(v.items) && typeof v.trainingCount === "number"); }
  setTraining(bundleId: string, inTraining: boolean) { return this.send(`library/rules/${encodeURIComponent(bundleId)}`, "PATCH", { inTraining }); }
  async downloadTraining() { return (await this.client.requestBlob("library/rules/training.xlsx")).data; }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function hasItems(value: Record<string, unknown>) { return Array.isArray(value.items); }
function isBundle(value: Record<string, unknown>) {
  return typeof value.bundleId === "string" && typeof value.name === "string" && Array.isArray(value.cases) && Array.isArray(value.events);
}
function expect<T>(value: unknown, check: (value: Record<string, unknown>) => boolean): T {
  if (!isRecord(value) || !check(value)) throw createApiError("invalid-payload", "자료실 응답 형식이 올바르지 않습니다.", value);
  return value as T;
}
