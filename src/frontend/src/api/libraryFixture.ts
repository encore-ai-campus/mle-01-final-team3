import { createApiError } from "./errors";
import type {
  BundleDetail, BundleDraft, BundleStatus, BundleSummary, LawDetail, LawKind, LawProvision, LawSearchResult,
  LibraryApi, LibraryCase, NewBundle, RuleList, SavedProvision,
} from "./libraryApi";

/** 데모(fixture) 모드·테스트용 자료실. 백엔드 규칙(app/library/router.py)을 메모리에서 흉내 낸다. 문구는 시안 LR-1~45. */

type LawSeed = Omit<LawProvision, "rules" | "documentId" | "heading" | "depth"> & { heading?: string; depth?: number; group: string };
const DECREE_DOC = "식품 등의 표시ㆍ광고에 관한 법률 시행령";
const ANNEX = "부당한 표시 또는 광고의 내용(제3조제1항 관련)";
const LAWS: LawSeed[] = [
  { provisionId: "law:A8", docTitle: "식품 등의 표시ㆍ광고에 관한 법률", docKind: "LAW", ref: "제8조", heading: "부당한 표시 또는 광고행위의 금지", text: "제8조(부당한 표시 또는 광고행위의 금지)", group: "law:A8", depth: 0 },
  { provisionId: "law:A8:P1", docTitle: "식품 등의 표시ㆍ광고에 관한 법률", docKind: "LAW", ref: "제8조제1항", heading: "부당한 표시 또는 광고행위의 금지", text: "① 누구든지 식품등의 명칭ㆍ제조방법ㆍ성분 등 대통령령으로 정하는 사항에 관하여 다음 각 호의 어느 하나에 해당하는 표시 또는 광고를 하여서는 아니 된다.", group: "law:A8", depth: 1 },
  { provisionId: "law:A8:P1:I1", docTitle: "식품 등의 표시ㆍ광고에 관한 법률", docKind: "LAW", ref: "제8조제1항제1호", heading: "부당한 표시 또는 광고행위의 금지", text: "1. 질병의 예방ㆍ치료에 효능이 있는 것으로 인식할 우려가 있는 표시 또는 광고", group: "law:A8", depth: 2 },
  { provisionId: "dec:B1:1", docTitle: DECREE_DOC, docKind: "DECREE", ref: "별표 1 제1호", text: "1. 질병의 예방ㆍ치료에 효능이 있는 것으로 인식할 우려가 있는 다음 각 목의 표시 또는 광고", group: "dec:B1", depth: 1 },
  { provisionId: "dec:B1:1-다", docTitle: DECREE_DOC, docKind: "DECREE", ref: "별표 1 제1호 다목", text: "다. 질병의 특징적인 징후 또는 증상에 예방ㆍ치료 효과가 있다는 내용의 표시ㆍ광고", group: "dec:B1", depth: 2 },
  { provisionId: "dec:B1:5-다", docTitle: DECREE_DOC, docKind: "DECREE", ref: "별표 1 제5호 다목", text: "다. 각종 감사장 또는 체험기 등을 이용하거나 \"한방(韓方)\", \"특수제법\", \"주문쇄도\", \"단체추천\" 또는 이와 유사한 표현으로 소비자를 현혹하는 표시ㆍ광고", group: "dec:B1", depth: 2 },
  { provisionId: "dec:B1:5-차", docTitle: DECREE_DOC, docKind: "DECREE", ref: "별표 1 제5호 차목", text: "차. 이온수, 생명수, 약수 등 과학적 근거가 없는 추상적인 용어로 표현하는 표시ㆍ광고", group: "dec:B1", depth: 2 },
  { provisionId: "dec:B1:7-가", docTitle: DECREE_DOC, docKind: "DECREE", ref: "별표 1 제7호 가목", text: "가. 비교표시ㆍ광고의 경우 그 비교대상 및 비교기준이 명확하지 않거나 비교내용 및 비교방법이 적정하지 않은 내용의 표시ㆍ광고", group: "dec:B1", depth: 2 },
  { provisionId: "std:A2:3-사", docTitle: "식품등의 부당한 표시 또는 광고의 내용 기준", docKind: "NOTICE", ref: "제2조제3호 사목", heading: "부당한 표시 또는 광고의 내용", text: "사. 식품의약품안전처장이 고시한「식품첨가물의 기준 및 규격」에서 규정하고 있지 않는 명칭을 사용한 표시ㆍ광고(예시) \"무MSG\", \"MSG 무첨가\", \"무방부제\", \"방부제 무첨가\" 표시ㆍ광고", group: "std:A2", depth: 2 },
];

const CASES: LibraryCase[] = [
  { submissionId: "sub_c01", title: "곡물 셰이크", text: "더부룩함 없는 곡물 셰이크", productCategory: "GENERAL_FOOD", sentAt: "2026-12-15T10:20:00+09:00", flagMessages: ["근거 조문을 찾지 못했습니다."] },
  { submissionId: "sub_c02", title: "현미 누룽지", text: "먹고 나면 가벼워지는 현미 누룽지", productCategory: "GENERAL_FOOD", sentAt: "2026-12-14T15:00:00+09:00", flagMessages: ["근거 조문을 찾지 못했습니다."] },
  { submissionId: "sub_c03", title: "생강차", text: "속까지 따뜻해지는 생강차", productCategory: "GENERAL_FOOD", sentAt: "2026-12-14T11:00:00+09:00", flagMessages: ["근거 조문을 찾지 못했습니다."] },
  { submissionId: "sub_c04", title: "키즈 치즈스틱", text: "영양사가 고른 우리 아이 간식", productCategory: "CHILDREN_PREFERRED_FOOD", sentAt: "2026-12-12T09:30:00+09:00", flagMessages: ["근거 조문을 찾지 못했습니다."] },
  { submissionId: "sub_c05", title: "아로니아 스틱", text: "자연 그대로의 하루 한 포", productCategory: "GENERAL_FOOD", sentAt: "2026-12-11T16:40:00+09:00", flagMessages: ["근거 조문을 찾지 못했습니다."] },
  { submissionId: "sub_c11", title: "플레인 요거트", text: "아침마다 속 편한 요거트", productCategory: "GENERAL_FOOD", sentAt: "2026-12-14T09:00:00+09:00", flagMessages: [] },
  { submissionId: "sub_c12", title: "단호박 죽", text: "속이 편안해지는 아침 죽", productCategory: "GENERAL_FOOD", sentAt: "2026-12-11T09:00:00+09:00", flagMessages: [] },
  { submissionId: "sub_c21", title: "생과일 주스", text: "방부제 무첨가 생과일 주스", productCategory: "GENERAL_FOOD", sentAt: "2026-12-08T09:00:00+09:00", flagMessages: [] },
  { submissionId: "sub_c22", title: "딸기 잼", text: "방부제를 넣지 않은 수제 잼", productCategory: "GENERAL_FOOD", sentAt: "2026-12-05T09:00:00+09:00", flagMessages: [] },
];

const ME = { userId: "usr_demo", name: "법무 담당자 A" };
const fail = (status: number, code: string, message: string, fieldErrors?: { field: string; code: string }[]) => createApiError("http", message, { code, message, fieldErrors }, status);
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

interface StoredBundle extends Omit<BundleDetail, "caseCount" | "title" | "interpretation" | "cases"> { caseIds: string[] }

export class FixtureLibraryApi implements LibraryApi {
  private seq = 10;
  private readonly bundles: StoredBundle[] = [];
  /** 테스트에서 실패를 흉내 낼 때 쓴다 (예: "downloadTraining"). */
  public failNext: keyof LibraryApi | null = null;

  constructor() {
    const now = "2026-12-14T10:00:00+09:00";
    this.bundles.push(
      { bundleId: "bnd_001", name: "속 편한", note: "소화가 잘된다는 뜻으로 읽히는 표현", status: "DRAFTING", expression: "속 편한", meaning: "소화 증상을 개선하는 효과", reason: "더부룩함 같은 증상이 나아진다는 뜻으로 소비자가 받아들일 수 있습니다.", result: "NEEDS_FIX", provisions: [this.snapshot("dec:B1:1-다")], inTraining: true, createdBy: ME, createdAt: now, registeredBy: null, registeredAt: null, events: [{ action: "CREATED", detail: "사례 2건", actor: ME, occurredAt: now }], caseIds: ["sub_c11", "sub_c12"] },
      { bundleId: "bnd_002", name: "방부제 무첨가", note: "쓰지 않은 성분을 강조하는 표현", status: "REGISTERED", expression: "방부제 무첨가", meaning: "쓰지 않는 표현", reason: "원래 쓰지 않는 성분을 강조하면 다른 제품에는 들어 있는 것처럼 소비자가 받아들일 수 있습니다.", result: "UNSUITABLE", provisions: [this.snapshot("std:A2:3-사")], inTraining: true, createdBy: ME, createdAt: "2026-12-08T14:30:00+09:00", registeredBy: ME, registeredAt: "2026-12-09T16:05:00+09:00", events: [{ action: "REGISTERED", detail: "AI 학습 자료 포함", actor: ME, occurredAt: "2026-12-09T16:05:00+09:00" }, { action: "CREATED", detail: "사례 2건", actor: ME, occurredAt: "2026-12-08T14:30:00+09:00" }], caseIds: ["sub_c21", "sub_c22"] },
    );
  }

  private guard(name: keyof LibraryApi) {
    if (this.failNext === name) { this.failNext = null; throw fail(500, "INTERNAL_ERROR", "일시적인 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."); }
  }
  private snapshot(provisionId: string): SavedProvision {
    const law = LAWS.find((item) => item.provisionId === provisionId);
    if (!law) throw fail(422, "VALIDATION_ERROR", "찾을 수 없는 근거 조문이 있습니다. 법령 원문에서 다시 골라 주세요.", [{ field: "provisionIds", code: "NOT_FOUND" }]);
    return { provisionId: law.provisionId, docTitle: law.docTitle, docKind: law.docKind, ref: law.ref, text: law.text };
  }
  private law(seed: LawSeed): LawProvision {
    const rules = this.bundles.filter((b) => b.provisions.some((p) => p.provisionId === seed.provisionId)).map((b) => ({ bundleId: b.bundleId, title: title(b), status: b.status }));
    return { provisionId: seed.provisionId, documentId: seed.docTitle, docTitle: seed.docTitle, docKind: seed.docKind, ref: seed.ref, heading: seed.heading ?? ANNEX, text: seed.text, depth: seed.depth ?? 0, rules };
  }
  private find(bundleId: string): StoredBundle {
    const bundle = this.bundles.find((b) => b.bundleId === bundleId);
    if (!bundle) throw fail(404, "NOT_FOUND", "사례 묶음을 찾을 수 없습니다.");
    return bundle;
  }
  private drafting(bundleId: string): StoredBundle {
    const bundle = this.find(bundleId);
    if (bundle.status !== "DRAFTING") throw fail(409, "STATE_CONFLICT", "규칙으로 등록된 묶음은 바꿀 수 없습니다.");
    return bundle;
  }
  private summary(b: StoredBundle): BundleSummary {
    return { bundleId: b.bundleId, name: b.name, note: b.note, status: b.status, caseCount: b.caseIds.length, title: title(b), result: b.result, provisions: b.provisions, inTraining: b.inTraining, createdBy: b.createdBy, createdAt: b.createdAt, registeredBy: b.registeredBy, registeredAt: b.registeredAt };
  }
  private detail(b: StoredBundle): BundleDetail {
    const { caseIds, ...rest } = b;
    return clone({ ...rest, ...this.summary(b), interpretation: b.expression && b.meaning ? `‘${b.expression}’은(는) ${b.meaning}(으)로 해석될 필요가 있다.` : null, cases: CASES.filter((c) => caseIds.includes(c.submissionId)) });
  }
  private event(b: StoredBundle, action: string, detail: string | null = null) {
    b.events.unshift({ action, detail, actor: ME, occurredAt: new Date().toISOString() });
  }
  private bundled() { return new Set(this.bundles.flatMap((b) => b.caseIds)); }
  private take(b: StoredBundle, ids: string[]) {
    const unique = [...new Set(ids)];
    if (unique.some((id) => !CASES.some((c) => c.submissionId === id))) throw fail(404, "NOT_FOUND", "사례로 넣을 수 없는 건이 있습니다. 목록을 새로고침해 주세요.");
    const taken = this.bundled();
    if (unique.some((id) => taken.has(id))) throw fail(409, "ALREADY_BUNDLED", "이미 다른 묶음에 들어간 건이 있습니다. 목록을 새로고침해 주세요.");
    b.caseIds.push(...unique);
    return unique.length;
  }
  private apply(b: StoredBundle, draft: BundleDraft) {
    if (draft.expression !== undefined) b.expression = draft.expression.trim() || null;
    if (draft.meaning !== undefined) b.meaning = draft.meaning.trim() || null;
    if (draft.reason !== undefined) b.reason = draft.reason.trim() || null;
    if (draft.result !== undefined) b.result = draft.result;
    if (draft.inTraining !== undefined) b.inTraining = draft.inTraining;
    if (draft.provisionIds) b.provisions = draft.provisionIds.map((id) => b.provisions.find((p) => p.provisionId === id) ?? this.snapshot(id));
  }

  async searchLaws(q: string, kind?: LawKind): Promise<LawSearchResult> {
    this.guard("searchLaws");
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const hits = LAWS.filter((law) => (!kind || law.docKind === kind) && words.every((w) => `${law.docTitle} ${law.ref} ${law.text}`.toLowerCase().includes(w)));
    return { items: hits.map((law) => this.law(law)), total: hits.length };
  }
  async getLaw(provisionId: string): Promise<LawDetail> {
    this.guard("getLaw");
    const seed = LAWS.find((law) => law.provisionId === provisionId);
    if (!seed) throw fail(404, "NOT_FOUND", "조문을 찾을 수 없습니다. 법령 사본이 새로 들어왔을 수 있으니 다시 검색해 주세요.");
    const sameDoc = LAWS.filter((law) => law.docTitle === seed.docTitle);
    const toc = [...new Map(sameDoc.map((law) => [law.group, law])).values()].map((law) => ({ provisionId: law.provisionId, ref: law.ref, heading: law.heading ?? ANNEX }));
    return { provision: this.law(seed), group: sameDoc.filter((law) => law.group === seed.group).map((law) => this.law(law)), toc };
  }
  async listCases(q?: string) {
    this.guard("listCases");
    const taken = this.bundled();
    return clone(CASES.filter((c) => !taken.has(c.submissionId) && (!q || `${c.text} ${c.title}`.includes(q))));
  }
  async listBundles(query: { q?: string; status?: BundleStatus } = {}) {
    this.guard("listBundles");
    const order = (b: StoredBundle) => (b.status === "DRAFTING" ? 0 : 1);
    return clone(this.bundles.filter((b) => (!query.status || b.status === query.status) && (!query.q || `${b.name} ${b.note ?? ""}`.includes(query.q)))
      .sort((a, b) => order(a) - order(b)).map((b) => this.summary(b)));
  }
  async createBundle(input: NewBundle) {
    this.guard("createBundle");
    const name = input.name.trim().replace(/^[‘'"]+|[’'"]+$/g, "").trim();
    if (!name) throw fail(422, "VALIDATION_ERROR", "묶음 이름을 입력해 주세요.", [{ field: "name", code: "REQUIRED" }]);
    if (this.bundles.some((b) => b.name.toLowerCase() === name.toLowerCase())) throw fail(409, "DUPLICATE_NAME", "같은 이름의 묶음이 있습니다. 기존 묶음에 넣거나 다른 이름을 써 주세요.");
    const now = new Date().toISOString();
    const bundle: StoredBundle = { bundleId: `bnd_${String(++this.seq).padStart(3, "0")}`, name, note: input.note?.trim() || null, status: "DRAFTING", expression: null, meaning: null, reason: null, result: null, provisions: [], inTraining: true, createdBy: ME, createdAt: now, registeredBy: null, registeredAt: null, events: [], caseIds: [] };
    const count = this.take(bundle, input.submissionIds);
    this.bundles.push(bundle);
    this.event(bundle, "CREATED", `사례 ${count}건`);
    return this.detail(bundle);
  }
  async getBundle(bundleId: string) { this.guard("getBundle"); return this.detail(this.find(bundleId)); }
  async saveBundle(bundleId: string, draft: BundleDraft) {
    this.guard("saveBundle");
    const b = this.drafting(bundleId);
    this.apply(b, draft);
    return this.detail(b);
  }
  async addCases(bundleId: string, submissionIds: string[]) {
    this.guard("addCases");
    const b = this.drafting(bundleId);
    this.event(b, "CASES_ADDED", `사례 ${this.take(b, submissionIds)}건`);
    return this.detail(b);
  }
  async removeCase(bundleId: string, submissionId: string) {
    this.guard("removeCase");
    const b = this.drafting(bundleId);
    if (!b.caseIds.includes(submissionId)) throw fail(404, "NOT_FOUND", "이 묶음에 없는 사례입니다.");
    b.caseIds = b.caseIds.filter((id) => id !== submissionId);
    this.event(b, "CASE_REMOVED");
    return this.detail(b);
  }
  async addProvision(bundleId: string, provisionId: string) {
    this.guard("addProvision");
    const b = this.drafting(bundleId);
    if (b.provisions.some((p) => p.provisionId === provisionId)) throw fail(409, "ALREADY_ADDED", "이미 이 묶음의 근거 조문에 들어 있습니다.");
    b.provisions = [...b.provisions, this.snapshot(provisionId)];
    return this.detail(b);
  }
  async registerBundle(bundleId: string, draft: BundleDraft) {
    this.guard("registerBundle");
    const b = this.drafting(bundleId);
    this.apply(b, draft);
    const missing = ([["expression", b.expression], ["meaning", b.meaning], ["reason", b.reason], ["result", b.result], ["provisionIds", b.provisions.length]] as const).filter(([, value]) => !value).map(([field]) => field as string);
    if (!b.caseIds.length) missing.push("cases");
    if (missing.length) throw fail(422, "VALIDATION_ERROR", "규칙으로 등록하려면 빈칸을 모두 채워 주세요.", missing.map((field) => ({ field, code: "REQUIRED" })));
    b.status = "REGISTERED"; b.registeredBy = ME; b.registeredAt = new Date().toISOString();
    this.event(b, "REGISTERED", b.inTraining ? "AI 학습 자료 포함" : "AI 학습 자료 제외");
    return this.detail(b);
  }
  async listRules(): Promise<RuleList> {
    this.guard("listRules");
    const rules = this.bundles.filter((b) => b.status === "REGISTERED").sort((a, b) => (b.registeredAt ?? "").localeCompare(a.registeredAt ?? ""));
    return clone({ items: rules.map((b) => this.summary(b)), trainingCount: rules.filter((b) => b.inTraining).length });
  }
  async setTraining(bundleId: string, inTraining: boolean) {
    this.guard("setTraining");
    const b = this.find(bundleId);
    if (b.status !== "REGISTERED") throw fail(409, "STATE_CONFLICT", "규칙으로 등록한 뒤에 바꿀 수 있습니다.");
    if (b.inTraining !== inTraining) { b.inTraining = inTraining; this.event(b, inTraining ? "TRAINING_ON" : "TRAINING_OFF"); }
    return this.detail(b);
  }
  async downloadTraining() {
    this.guard("downloadTraining");
    const rules = this.bundles.filter((b) => b.status === "REGISTERED" && b.inTraining);
    if (!rules.length) throw fail(409, "NO_TRAINING_RULES", "AI 학습 자료에 넣은 규칙이 없습니다.");
    return new Blob([rules.map((b) => title(b)).join("\n")], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
  }
}

function title(b: Pick<StoredBundle, "expression" | "meaning" | "name">) {
  return b.expression && b.meaning ? `‘${b.expression}’은(는) ${b.meaning}(으)로 봅니다` : `‘${b.name}’ 사례 묶음`;
}
