import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { createApiError } from "../api/errors";
import { FixtureLibraryApi } from "../api/libraryFixture";
import { RestLibraryApi } from "../api/libraryApi";
import type { RestClient } from "../api/restClient";
import { ReviewToastProvider } from "../components/ui/ReviewToast";
import { LibraryPage } from "./LibraryPage";
import { RulesPage } from "./RulesPage";

function renderAt(path: string, api = new FixtureLibraryApi()) {
  render(<MemoryRouter initialEntries={[path]}><ReviewToastProvider>{path.startsWith("/rules") ? <RulesPage api={api} /> : <LibraryPage api={api} />}</ReviewToastProvider></MemoryRouter>);
  return { api, user: userEvent.setup() };
}

describe("자료실: 사례 모아보기", () => {
  it("탭으로 오가고, 사례를 누르면 문구와 의견이 옆에서 열린다", async () => {
    const { user } = renderAt("/library");
    await user.click(screen.getByRole("link", { name: "사례 모아보기" }));
    expect(await screen.findByText("전체 5건 · 최근 의견 순")).toBeInTheDocument();
    expect(screen.getByText(/사례가 2건 이상 모이면 AI가/)).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument(); // 초안은 자동으로 생긴다
    await user.click(screen.getByRole("button", { name: /새봄 유산균 요거트/ }));
    const drawer = screen.getByRole("dialog", { name: "새봄 유산균 요거트" });
    expect(within(drawer).getByText(/‘면역력’을 빼 주세요/)).toBeInTheDocument();
    expect(within(drawer).getByText("면역력을 높여 주는", { selector: "mark" })).toBeInTheDocument();
    expect(within(drawer).getByText("일반식품에 면역 기능 표현 금지")).toBeInTheDocument();
    expect(within(drawer).getByRole("link", { name: "규칙 보기" })).toHaveAttribute("href", "/rules?rule=rule_1");
    expect(within(drawer).getByRole("link", { name: "보고서 전체 열기" })).toHaveAttribute("href", "/legal-submissions/sub_7");
  });

  it("처음엔 최근 30일만 보고, 규칙 없는 사례만 거르고, 실패하면 다시 시도한다", async () => {
    const api = new FixtureLibraryApi();
    const list = vi.spyOn(api, "listCases");
    api.failNext = "listCases";
    const { user } = renderAt("/library?tab=cases", api);
    expect(list).toHaveBeenCalledWith({ days: 30 });
    await user.click(await screen.findByRole("button", { name: "다시 시도" }));
    await screen.findByText("전체 5건 · 최근 의견 순");
    await user.selectOptions(screen.getByRole("combobox", { name: "사내 규칙" }), "NONE");
    expect(await screen.findByText(/^1건 · 법무 의견이 ‘문제없음’인/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /키즈 치즈스틱/ })).toBeInTheDocument();
  });

  it("조건에 맞는 게 없는 것과 사례가 아예 없는 것을 구분한다", async () => {
    const api = new FixtureLibraryApi();
    const list = vi.spyOn(api, "listCases").mockImplementation(async (query) => ({ items: [], total: query.days ? 0 : 3 }));
    const { user } = renderAt("/library?tab=cases", api);
    expect(await screen.findByText("조건에 맞는 사례가 없습니다.")).toBeInTheDocument();
    list.mockResolvedValue({ items: [], total: 0 });
    await user.selectOptions(screen.getByRole("combobox", { name: "분류" }), "GENERAL_FOOD");
    expect(await screen.findByText("아직 모인 사례가 없습니다")).toBeInTheDocument();
  });
});

describe("자료실: 사내 규칙", () => {
  it("예전 주소(자료실 사내 규칙 탭)는 사이드바 메뉴의 사내 규칙으로 보낸다", async () => {
    const api = new FixtureLibraryApi();
    render(<MemoryRouter initialEntries={["/library?tab=rules"]}><ReviewToastProvider><Routes>
      <Route path="/library" element={<LibraryPage api={api} />} /><Route path="/rules" element={<RulesPage api={api} />} />
    </Routes></ReviewToastProvider></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "사내 규칙", level: 1 })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "사내 규칙" })).not.toBeInTheDocument(); // 자료실 탭에서 빠짐
  });

  it("초안을 고쳐서 승인하면 번호가 붙은 규칙이 된다", async () => {
    const { api, user } = renderAt("/rules");
    const approve = vi.spyOn(api, "approveRule");
    await user.click(await screen.findByRole("link", { name: "검토하기" }));
    expect(await screen.findByText("사례 2건에서 만든 규칙")).toBeInTheDocument();
    expect(screen.getByText(/GPT로 작성/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "고치기" }));
    await user.click(screen.getByRole("button", { name: "속 편한 빼기" }));
    await user.type(screen.getByRole("textbox", { name: "표현 추가" }), "가벼워지는{Enter}");
    // 12/24: 빈 입력창에서 Backspace를 누르면 마지막 태그가 빠진다 (velog 태그 입력처럼)
    await user.type(screen.getByRole("textbox", { name: "표현 추가" }), "{Backspace}");
    expect(screen.queryByRole("button", { name: "가벼워지는 빼기" })).not.toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "표현 추가" }), "가벼워지는{Enter}");
    await user.type(screen.getByRole("textbox", { name: "근거 조문 검색" }), "체험기{Enter}");
    await user.click(await screen.findByRole("button", { name: /별표 1 제5호 다목/ }));
    await user.click(screen.getByRole("button", { name: "고친 내용으로 승인" }));
    expect(approve).toHaveBeenCalledWith("rule_2", expect.objectContaining({
      phrases: ["더부룩함 없는", "가벼워지는"],
      lawRefs: ["식품 등의 표시ㆍ광고에 관한 법률 제8조 제1항 제1호", "식품 등의 표시ㆍ광고에 관한 법률 시행령 별표 1 제5호 다목"],
    }));
    expect(await screen.findByText(/R-2로 등록했습니다/)).toBeInTheDocument();
    expect(await screen.findByText(/승인 기다리는 초안이 없습니다/)).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "R-2 사용" })).toBeChecked();
    expect(screen.getByText("방금 등록")).toBeInTheDocument();
  });

  it("초안은 이유를 골라 버리고, 규칙은 확인한 뒤 끈다", async () => {
    const { api, user } = renderAt("/rules?rule=rule_2");
    const drop = vi.spyOn(api, "dropDraft");
    await user.click(await screen.findByRole("button", { name: "버리기" }));
    const dialog = screen.getByRole("dialog", { name: "이 초안을 버릴까요?" });
    await user.click(within(dialog).getByRole("radio", { name: "이미 있는 규칙과 겹침" }));
    await user.click(within(dialog).getByRole("button", { name: "버리기" }));
    expect(drop).toHaveBeenCalledWith("rule_2", "이미 있는 규칙과 겹침");
    const toggle = await screen.findByRole("switch", { name: "R-1 사용" });
    await user.click(toggle);
    expect(toggle).toBeChecked();
    expect(screen.getByText(/걸린 횟수 1회/)).toBeInTheDocument();
    await user.click(within(screen.getByRole("dialog", { name: "R-1 규칙을 미사용으로 바꿀까요?" })).getByRole("button", { name: "미사용으로 바꾸기" }));
    await waitFor(() => expect(screen.getByRole("switch", { name: "R-1 사용" })).not.toBeChecked());
    const tabs = within(screen.getByRole("group", { name: "사용 여부" }));
    expect(tabs.getByRole("button", { name: "미사용1" })).toBeInTheDocument();
    await user.click(tabs.getByRole("button", { name: /^사용/ }));
    expect(screen.queryByRole("switch", { name: "R-1 사용" })).not.toBeInTheDocument();
    await user.click(tabs.getByRole("button", { name: "미사용1" }));
    expect(screen.getByRole("switch", { name: "R-1 사용" })).toBeInTheDocument();
  });

  it("만드는 중이면 끝날 때까지 다시 조회하고, 실패하면 다시 만들 수 있다", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const api = new FixtureLibraryApi();
      const list = await api.listRules();
      const as = (status: "MAKING" | "FAILED") => ({ ...list, drafts: [{ ...list.drafts[0], status, rule: null }] });
      vi.spyOn(api, "listRules").mockResolvedValueOnce(as("MAKING")).mockResolvedValue(as("FAILED"));
      const retry = vi.spyOn(api, "retryDraft").mockResolvedValue(list.drafts[0]);
      renderAt("/rules", api);
      expect(await screen.findByText("AI가 초안을 만드는 중")).toBeInTheDocument();
      await vi.advanceTimersByTimeAsync(2100);
      (await screen.findByRole("button", { name: "다시 만들기" })).click();
      await waitFor(() => expect(retry).toHaveBeenCalledWith("rule_2"));
    } finally { vi.useRealTimers(); }
  });

  it("규칙 상세에 걸린 보고서가 보인다", async () => {
    renderAt("/rules?rule=rule_1");
    expect(await screen.findByRole("link", { name: "단호박 스프" })).toHaveAttribute("href", "/legal-submissions/sub_9");
    expect(screen.getByText(/AI 초안\(사례 2건\) → 법무 담당자 A 승인/)).toBeInTheDocument();
  });

  it("목록에서 누르면 상세를 받기 전에 목록에 있던 규칙 내용부터 보인다", async () => {
    const api = new FixtureLibraryApi();
    let finish: () => void = () => {};
    const getRule = api.getRule.bind(api);
    vi.spyOn(api, "getRule").mockImplementation((ruleId) => new Promise((resolve) => { finish = () => resolve(getRule(ruleId)); }));
    const { user } = renderAt("/rules", api);
    await user.click(await screen.findByRole("link", { name: "일반식품에 면역 기능 표현 금지" }));
    expect(screen.getByRole("heading", { name: /일반식품에 면역 기능 표현 금지/ })).toBeInTheDocument();
    expect(screen.getAllByText("불러오는 중").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "고치기" })).toBeDisabled(); // 다 받기 전에는 고치지 못한다
    finish();
    expect(await screen.findByRole("link", { name: "단호박 스프" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "고치기" })).toBeEnabled();
  });

  it("근거 조문을 누르면 원문이 열리고, 자료실에 없으면 알려 준다", async () => {
    const api = new FixtureLibraryApi();
    const { user } = renderAt("/rules?rule=rule_1", api);
    const law = await screen.findByRole("button", { name: /제8조 제1항 제1호/ });
    await user.click(law);
    const dialog = await screen.findByRole("dialog", { name: "식품 등의 표시ㆍ광고에 관한 법률" });
    await user.click(within(dialog).getByRole("button", { name: /닫기/ }));
    vi.spyOn(api, "findLaw").mockRejectedValue(createApiError("http", "없음", { code: "NOT_FOUND", message: "없음" }, 404));
    await user.click(law);
    expect(await screen.findByText("자료실에 원문이 없는 조문입니다.")).toBeInTheDocument();
  });
});

it("REST 주소와 본문을 백엔드 계약대로 보낸다", async () => {
  const rule = { ruleId: "rule_1", status: "ACTIVE", phrases: [], lawRefs: [] };
  const request = vi.fn().mockResolvedValue({ data: rule });
  const api = new RestLibraryApi({ request } as unknown as RestClient);
  const content = { rule: "금지", productCategory: null, phrases: ["면역"], lawRefs: [] };
  await api.retryDraft("rule_1");
  await api.approveRule("rule_1", content);
  await api.editRule("rule_1", content);
  await api.setRuleEnabled("rule_1", false);
  await api.dropDraft("rule_1");
  request.mockResolvedValue({ data: { items: [], total: 0 } });
  await api.listCases({ q: "면역", linked: "NONE", days: 7 }, 20);
  request.mockResolvedValue({ data: { provisionId: "law:x" } });
  expect(await api.findLaw("법률 제8조")).toBe("law:x");
  expect(request.mock.calls).toEqual([
    ["library/rules/rule_1/retry", { method: "POST", body: undefined }],
    ["library/rules/rule_1/approve", { method: "POST", body: content }],
    ["library/rules/rule_1", { method: "PATCH", body: content }],
    ["library/rules/rule_1/enabled", { method: "POST", body: { enabled: false } }],
    ["library/rules/rule_1/drop", { method: "POST", body: { reason: null } }],
    [`library/cases?${new URLSearchParams({ q: "면역", linked: "NONE", days: "7", offset: "20" })}`],
    [`library/laws/find?${new URLSearchParams({ ref: "법률 제8조" })}`],
  ]);
});
