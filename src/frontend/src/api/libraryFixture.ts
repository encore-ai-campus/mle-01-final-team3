import { createApiError } from "./errors";
import type { CaseList, CaseListItem, CaseQuery, CompanyRule, LawDetail, LawKind, LawProvision, LawSearchResult, LegalCase, LibraryApi, RuleContent, RuleDetail, RuleHit, RuleInUse, RuleList } from "./libraryApi";

/** 데모(fixture) 모드·테스트용 자료실. 백엔드 규칙(app/library/router.py)을 메모리에서 흉내 낸다. 문구는 시안 LR-1~5, RC-1, RR-1. */

type LawSeed = Omit<LawProvision, "documentId" | "heading" | "depth" | "groupId"> & { heading?: string; depth?: number; group: string };
const DECREE_DOC = "식품 등의 표시ㆍ광고에 관한 법률 시행령";
const ANNEX = "부당한 표시 또는 광고의 내용(제3조제1항 관련)";
const LAWS: LawSeed[] = [
  { provisionId: "law:A8", docTitle: "식품 등의 표시ㆍ광고에 관한 법률", docKind: "LAW", ref: "제8조", heading: "부당한 표시 또는 광고행위의 금지", text: "제8조(부당한 표시 또는 광고행위의 금지)", group: "law:A8", depth: 0 },
  { provisionId: "law:A8:P1", docTitle: "식품 등의 표시ㆍ광고에 관한 법률", docKind: "LAW", ref: "제8조제1항", heading: "부당한 표시 또는 광고행위의 금지", text: "① 누구든지 식품등의 명칭ㆍ제조방법ㆍ성분 등 대통령령으로 정하는 사항에 관하여 다음 각 호의 어느 하나에 해당하는 표시 또는 광고를 하여서는 아니 된다.", group: "law:A8", depth: 1 },
  { provisionId: "law:A8:P1:I1", docTitle: "식품 등의 표시ㆍ광고에 관한 법률", docKind: "LAW", ref: "제8조제1항제1호", heading: "부당한 표시 또는 광고행위의 금지", text: "1. 질병의 예방ㆍ치료에 효능이 있는 것으로 인식할 우려가 있는 표시 또는 광고", group: "law:A8", depth: 2 },
  { provisionId: "dec:A3:P1", docTitle: DECREE_DOC, docKind: "DECREE", ref: "제3조제1항", heading: "부당한 표시 또는 광고의 내용", text: "① 법 제8조제1항 각 호에 따른 부당한 표시 또는 광고의 구체적인 내용은 별표 1과 같다.", group: "dec:A3", depth: 1 },
  { provisionId: "dec:B1:1", docTitle: DECREE_DOC, docKind: "DECREE", ref: "별표 1 제1호", text: "1. 질병의 예방ㆍ치료에 효능이 있는 것으로 인식할 우려가 있는 다음 각 목의 표시 또는 광고", group: "dec:B1", depth: 1 },
  { provisionId: "dec:B1:1-다", docTitle: DECREE_DOC, docKind: "DECREE", ref: "별표 1 제1호 다목", text: "다. 질병의 특징적인 징후 또는 증상에 예방ㆍ치료 효과가 있다는 내용의 표시ㆍ광고", group: "dec:B1", depth: 2 },
  { provisionId: "dec:B1:5-다", docTitle: DECREE_DOC, docKind: "DECREE", ref: "별표 1 제5호 다목", text: "다. 각종 감사장 또는 체험기 등을 이용하거나 \"한방(韓方)\", \"특수제법\", \"주문쇄도\", \"단체추천\" 또는 이와 유사한 표현으로 소비자를 현혹하는 표시ㆍ광고", group: "dec:B1", depth: 2 },
  { provisionId: "dec:B1:5-차", docTitle: DECREE_DOC, docKind: "DECREE", ref: "별표 1 제5호 차목", text: "차. 이온수, 생명수, 약수 등 과학적 근거가 없는 추상적인 용어로 표현하는 표시ㆍ광고", group: "dec:B1", depth: 2 },
  { provisionId: "dec:B1:7-가", docTitle: DECREE_DOC, docKind: "DECREE", ref: "별표 1 제7호 가목", text: "가. 비교표시ㆍ광고의 경우 그 비교대상 및 비교기준이 명확하지 않거나 비교내용 및 비교방법이 적정하지 않은 내용의 표시ㆍ광고", group: "dec:B1", depth: 2 },
  { provisionId: "std:A2:3-사", docTitle: "식품등의 부당한 표시 또는 광고의 내용 기준", docKind: "NOTICE", ref: "제2조제3호 사목", heading: "부당한 표시 또는 광고의 내용", text: "사. 식품의약품안전처장이 고시한「식품첨가물의 기준 및 규격」에서 규정하고 있지 않는 명칭을 사용한 표시ㆍ광고(예시) \"무MSG\", \"MSG 무첨가\", \"무방부제\", \"방부제 무첨가\" 표시ㆍ광고", group: "std:A2", depth: 2 },
];

const LAW8 = "식품 등의 표시ㆍ광고에 관한 법률 제8조 제1항 제1호";
const lawyer = { userId: "usr_legal", name: "법무 담당자 A" };
const legalCase = (id: number, title: string, adText: string, opinion: string, day: string, productCategory: LegalCase["productCategory"] = "GENERAL_FOOD"): LegalCase =>
  ({ submissionId: `sub_${id}`, title, productCategory, decision: "SUITABLE", reviewedText: `${adText} ${title}`, adTexts: [adText], opinion, reviewer: lawyer, decidedAt: `2026-12-${day}T10:00:00+09:00` });
const CASES: LegalCase[] = [
  legalCase(7, "새봄 유산균 요거트", "면역력을 높여 주는", "면역 기능 표현은 일반식품에 쓸 수 없습니다. ‘면역력’을 빼 주세요.", "20"),
  legalCase(6, "홍삼 스틱 골드", "하루 한 포로 면역력 강화", "건강기능식품으로 오인할 수 있어 ‘면역력 강화’를 빼 주세요.", "16"),
  legalCase(5, "곡물 셰이크", "더부룩함 없는", "소화 개선 효능으로 읽힐 수 있습니다. 식감 표현으로 바꿔 주세요.", "15"),
  legalCase(4, "키즈 치즈스틱", "고소한 치즈가 길게", "맛과 모양 설명이라 문제없습니다.", "15", "CHILDREN_PREFERRED_FOOD"),
  legalCase(3, "현미 누룽지", "먹고 나면 가벼워지는", "체중·소화 효과로 오해할 수 있어 수정이 필요합니다.", "14"),
];
type RuleSeed = CompanyRule & { caseIds: string[]; hits: RuleHit[] };
const ruleSeed = (values: Partial<RuleSeed> & Pick<RuleSeed, "ruleId" | "status">): RuleSeed =>
  ({ code: null, rule: null, productCategory: "GENERAL_FOOD", phrases: [], lawRefs: [], reason: null, createdAt: "2026-12-18T10:00:00+09:00", approvedAt: null, caseIds: [], hits: [], ...values });

/** 한 번에 주는 건수. 백엔드 기본 30건과 달리 데모 조가 4개라 작게 둬서 [더 보기]를 볼 수 있게 한다 */
const PAGE = 3;
const fail = (status: number, code: string, message: string) => createApiError("http", message, { code, message }, status);

export class FixtureLibraryApi implements LibraryApi {
  /** 테스트에서 실패를 흉내 낼 때 쓴다 (예: "searchLaws"). */
  public failNext: keyof LibraryApi | null = null;
  private seeds: RuleSeed[] = [
    ruleSeed({ ruleId: "rule_2", status: "DRAFT", rule: "일반식품에 소화 기능을 암시하는 표현 금지", phrases: ["더부룩함 없는", "속 편한"], lawRefs: [LAW8], reason: "소화 기능으로 읽히는 표현", caseIds: ["sub_5", "sub_3"] }),
    ruleSeed({ ruleId: "rule_1", status: "ACTIVE", code: "R-1", rule: "일반식품에 면역 기능 표현 금지", phrases: ["면역력을 높여", "면역력 강화"], lawRefs: [LAW8], approvedAt: "2026-12-18T11:00:00+09:00", caseIds: ["sub_7", "sub_6"],
      hits: [{ submissionId: "sub_9", title: "단호박 스프", matchedTexts: ["면역력을 높여"], legalStatus: "OPINION_SENT", opinion: "면역 표현을 빼 주세요.", sentAt: "2026-12-19T10:00:00+09:00", decidedAt: "2026-12-19T11:00:00+09:00" }] }),
  ];

  private guard(name: keyof LibraryApi) {
    if (this.failNext === name) { this.failNext = null; throw fail(500, "INTERNAL_ERROR", "일시적인 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."); }
  }
  private law(seed: LawSeed): LawProvision {
    return { provisionId: seed.provisionId, documentId: seed.docTitle, docTitle: seed.docTitle, docKind: seed.docKind, ref: seed.ref, heading: seed.heading ?? ANNEX, text: seed.text, depth: seed.depth ?? 0, groupId: seed.group };
  }

  async searchLaws(q: string, kind?: LawKind, offset = 0): Promise<LawSearchResult> {
    this.guard("searchLaws");
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) { // 검색어가 없으면 조·별표(group)마다 맨 앞 줄만, 아래 개수와 함께
      const heads = LAWS.filter((law, index) => (!kind || law.docKind === kind) && LAWS.findIndex((other) => other.group === law.group) === index);
      return { items: heads.slice(offset, offset + PAGE).map((law) => ({ ...this.law(law), childCount: LAWS.filter((other) => other.group === law.group).length - 1 })), total: heads.length };
    }
    const hits = LAWS.filter((law) => (!kind || law.docKind === kind) && words.every((w) => `${law.docTitle} ${law.ref} ${law.text}`.toLowerCase().includes(w)));
    return { items: hits.slice(offset, offset + PAGE).map((law) => this.law(law)), total: hits.length };
  }
  async getLawChildren(provisionId: string) {
    this.guard("getLawChildren");
    const seed = LAWS.find((law) => law.provisionId === provisionId);
    const group = seed ? LAWS.filter((law) => law.group === seed.group) : [];
    return group.slice(group.indexOf(seed!) + 1).map((law) => ({ provisionId: law.provisionId, ref: law.ref, heading: law.heading ?? ANNEX, text: law.text, depth: law.depth ?? 0, groupId: law.group }));
  }
  async getLaw(provisionId: string): Promise<LawDetail> {
    this.guard("getLaw");
    const seed = LAWS.find((law) => law.provisionId === provisionId);
    if (!seed) throw fail(404, "NOT_FOUND", "조문을 찾을 수 없습니다. 법령 사본이 새로 들어왔을 수 있으니 다시 검색해 주세요.");
    const rows = LAWS.filter((law) => law.docTitle === seed.docTitle).map((law) => ({ provisionId: law.provisionId, ref: law.ref, heading: law.heading ?? ANNEX, text: law.text, depth: law.depth ?? 0, groupId: law.group }));
    return { provision: this.law(seed), rows };
  }
  async findLaw(ref: string) {
    this.guard("findLaw");
    const compact = (value: string) => value.replace(/[\s·ㆍ]/g, "");
    const found = LAWS.find((law) => compact(law.docTitle + law.ref) === compact(ref));
    if (!found) throw fail(404, "NOT_FOUND", "자료실에서 조문을 찾을 수 없습니다.");
    return found.provisionId;
  }

  private seed(ruleId: string, ...allowed: RuleSeed["status"][]): RuleSeed {
    const seed = this.seeds.find((item) => item.ruleId === ruleId);
    if (!seed) throw fail(404, "NOT_FOUND", "규칙을 찾을 수 없습니다.");
    if (allowed.length && !allowed.includes(seed.status)) throw fail(409, "STATE_CONFLICT", "다른 담당자가 먼저 처리했습니다. 최신 상태를 다시 조회해 주세요.");
    return seed;
  }
  private view({ ruleId, status, code, rule, productCategory, phrases, lawRefs, reason, createdAt, approvedAt }: RuleSeed): CompanyRule {
    return { ruleId, status, code, rule, productCategory, phrases, lawRefs, reason, createdAt, approvedAt };
  }
  private withRules(item: LegalCase): CaseListItem {
    return { ...item, rules: this.seeds.filter((seed) => seed.status !== "FAILED" && seed.caseIds.includes(item.submissionId)).map(({ ruleId, code, status, rule }) => ({ ruleId, code, status, rule })) };
  }

  async listCases(query: CaseQuery, offset = 0): Promise<CaseList> {
    this.guard("listCases");
    const hits = CASES.map((item) => this.withRules(item)).filter((item) =>
      (!query.q || [item.title, item.reviewedText, item.opinion].some((value) => value?.includes(query.q!)))
      && (!query.category || item.productCategory === query.category)
      && (!query.linked || (query.linked === "LINKED") === item.rules.length > 0));
    return { items: hits.slice(offset, offset + 20), total: hits.length };
  }
  async listRules(): Promise<RuleList> {
    this.guard("listRules");
    const items = this.seeds.map((seed) => ({ ...this.view(seed), hitCount: seed.hits.length, caseTitles: CASES.filter((item) => seed.caseIds.includes(item.submissionId)).map((item) => item.title) }));
    return { drafts: items.filter((item) => !item.code), rules: items.filter((item) => item.code) };
  }
  async listRulesInUse(): Promise<RuleInUse[]> {
    this.guard("listRulesInUse");
    return this.seeds.filter((seed) => seed.status === "ACTIVE").map((seed) => this.view(seed))
      .sort((a, b) => Number(a.code?.slice(2)) - Number(b.code?.slice(2)))
      .map(({ ruleId, code, rule, productCategory, phrases, lawRefs, reason, approvedAt }) => ({ ruleId, code, rule, productCategory, phrases, lawRefs, reason, approvedAt }));
  }
  async getRule(ruleId: string): Promise<RuleDetail> {
    this.guard("getRule");
    const seed = this.seed(ruleId);
    return { ...this.view(seed), approvedBy: seed.code ? lawyer : null, cases: CASES.filter((item) => seed.caseIds.includes(item.submissionId)), hits: { total: seed.hits.length, items: seed.hits } };
  }
  async retryDraft(ruleId: string) { this.guard("retryDraft"); return this.change(this.seed(ruleId, "FAILED"), { status: "DRAFT" }); }
  async approveRule(ruleId: string, content: RuleContent) {
    this.guard("approveRule");
    const number = this.seeds.filter((seed) => seed.code).length + 1;
    return this.change(this.seed(ruleId, "DRAFT"), { ...content, status: "ACTIVE", code: `R-${number}`, approvedAt: "2026-12-21T10:00:00+09:00" });
  }
  async editRule(ruleId: string, content: RuleContent) { this.guard("editRule"); return this.change(this.seed(ruleId, "ACTIVE", "OFF"), content); }
  async dropDraft(ruleId: string) {
    this.guard("dropDraft");
    const seed = this.seed(ruleId, "DRAFT", "FAILED");
    this.seeds = this.seeds.filter((item) => item !== seed);
  }
  async setRuleEnabled(ruleId: string, enabled: boolean) { this.guard("setRuleEnabled"); return this.change(this.seed(ruleId, "ACTIVE", "OFF"), { status: enabled ? "ACTIVE" : "OFF" }); }
  private change(seed: RuleSeed, values: Partial<RuleSeed>): CompanyRule {
    Object.assign(seed, values);
    return this.view(seed);
  }
}
