import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { FixtureLibraryApi } from "../api/libraryFixture";
import { RestLibraryApi } from "../api/libraryApi";
import type { RestClient } from "../api/restClient";
import { ReviewToastProvider } from "../components/ui/ReviewToast";
import { LibraryBundlePage } from "./LibraryBundlePage";
import { LibraryPage } from "./LibraryPage";

function renderLibrary(path: string, api = new FixtureLibraryApi()) {
  render(<ReviewToastProvider><MemoryRouter initialEntries={[path]}><Routes>
    <Route path="/library/:tab" element={<LibraryPage api={api} />} />
    <Route path="/library/bundles/:bundleId" element={<LibraryBundlePage api={api} />} />
    <Route path="/library/rules/:bundleId" element={<LibraryBundlePage api={api} />} />
  </Routes></MemoryRouter></ReviewToastProvider>);
  return api;
}

describe("자료실: 법령 원문 검색", () => {
  it("검색 결과·원문 팝업·근거로 추가", async () => {
    const user = userEvent.setup();
    renderLibrary("/library/laws");
    expect(screen.getByRole("tab", { name: "법령 원문 검색" })).toHaveAttribute("aria-selected", "true");
    await user.type(screen.getByRole("textbox", { name: "법령 검색" }), "체험기");
    await user.click(screen.getByRole("button", { name: "검색" }));
    expect(await screen.findByText("1건")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /별표 1 제5호 다목/ }));
    const popup = await screen.findByRole("dialog", { name: "식품 등의 표시ㆍ광고에 관한 법률 시행령" });
    expect(within(popup).getByText(/사내 검토 규칙:/).parentElement).toHaveTextContent("없음");
    await user.click(within(popup).getByRole("button", { name: "사례 묶음에 근거로 추가" }));
    const pick = await screen.findByRole("dialog", { name: "근거 조문으로 추가" });
    expect(within(pick).getByRole("radio", { name: /속 편한/ })).toBeChecked();
    expect(within(pick).queryByText(/방부제 무첨가/)).not.toBeInTheDocument(); // 규칙으로 등록된 묶음은 고를 수 없다
    await user.click(within(pick).getByRole("button", { name: "추가" }));
    expect(await screen.findByText("‘속 편한’ 묶음에 근거 조문으로 추가했습니다.")).toBeInTheDocument();
  });

  it("결과가 없거나 불러오지 못하면 안내", async () => {
    const user = userEvent.setup();
    const api = renderLibrary("/library/laws");
    await user.click(screen.getByRole("button", { name: "제5호" }));
    expect(await screen.findByText("2건")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "고시" }));
    expect(await screen.findByText("찾는 조문이 없습니다.")).toBeInTheDocument();
    api.failNext = "searchLaws";
    await user.click(screen.getByRole("button", { name: "전체" }));
    expect(await screen.findByText("법령 자료를 불러오지 못했습니다.")).toBeInTheDocument();
  });
});

describe("자료실: 사례 모아보기", () => {
  it("선택하지 않으면 버튼이 꺼져 있고, 고른 건으로 새 묶음을 만든다", async () => {
    const user = userEvent.setup();
    renderLibrary("/library/cases");
    expect(await screen.findByText("‘속 편한’")).toBeInTheDocument();
    const create = screen.getByRole("button", { name: "새 묶음 만들기" });
    expect(create).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: "더부룩함 없는 곡물 셰이크 선택" }));
    await user.click(screen.getByRole("checkbox", { name: "먹고 나면 가벼워지는 현미 누룽지 선택" }));
    expect(screen.getByText("2건")).toBeInTheDocument();
    await user.click(create);
    const dialog = screen.getByRole("dialog", { name: "새 묶음 만들기" });
    await user.click(within(dialog).getByRole("button", { name: "만들기" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("묶음 이름을 입력해 주세요.");
    await user.type(within(dialog).getByLabelText("묶음 이름"), "속 편한");
    await user.click(within(dialog).getByRole("button", { name: "만들기" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("같은 이름의 묶음이 있습니다");
    await user.clear(within(dialog).getByLabelText("묶음 이름"));
    await user.type(within(dialog).getByLabelText("묶음 이름"), "가벼워지는");
    await user.click(within(dialog).getByRole("button", { name: "만들기" }));
    expect(await screen.findByRole("heading", { name: "‘가벼워지는’ 사례 묶음" })).toBeInTheDocument();
    expect(screen.getByText("묶인 사례 2건")).toBeInTheDocument();
  });

  it("기존 묶음에 넣으면 목록에서 빠진다", async () => {
    const user = userEvent.setup();
    renderLibrary("/library/cases");
    await user.click(await screen.findByRole("checkbox", { name: "속까지 따뜻해지는 생강차 선택" }));
    await user.click(screen.getByRole("button", { name: "기존 묶음에 넣기" }));
    const dialog = screen.getByRole("dialog", { name: "기존 묶음에 넣기" });
    await user.click(within(dialog).getByRole("button", { name: "넣기" }));
    expect(await screen.findByText("‘속 편한’ 묶음에 1건을 넣었습니다.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("checkbox", { name: "속까지 따뜻해지는 생강차 선택" })).not.toBeInTheDocument());
  });
});

describe("자료실: 묶음 → 규칙", () => {
  it("빈칸이 있으면 알려 주고, 채우면 확인창을 거쳐 등록한다", async () => {
    const user = userEvent.setup();
    renderLibrary("/library/bundles/bnd_001");
    const reason = await screen.findByLabelText("그렇게 보는 이유");
    await user.clear(reason);
    await user.click(screen.getByRole("button", { name: "규칙으로 등록" }));
    expect(screen.getByRole("alert")).toHaveTextContent("빈칸을 채워 주세요: 그렇게 보는 이유");
    expect(reason).toHaveAttribute("aria-invalid", "true");
    await user.type(reason, "더부룩함이 나아진다는 뜻으로 읽힙니다.");
    expect(screen.getByText("‘속 편한’은(는) 소화 증상을 개선하는 효과(으)로 봅니다.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "규칙으로 등록" }));
    const ask = screen.getByRole("dialog", { name: "규칙으로 등록할까요?" });
    expect(ask).toHaveTextContent("보완 필요 · 별표 1 제1호 다목 · 사례 2건 · AI 학습 자료 포함");
    await user.click(within(ask).getByRole("button", { name: "등록" }));
    expect(await screen.findByText("규칙으로 등록했습니다.")).toBeInTheDocument();
  });

  it("고친 내용이 있으면 나갈 때 확인하고, 사례 빼기도 확인한다", async () => {
    const user = userEvent.setup();
    renderLibrary("/library/bundles/bnd_001");
    await user.type(await screen.findByLabelText("해석"), " 같은 것");
    await user.click(screen.getByRole("link", { name: /사례 모아보기로/ }));
    const leave = screen.getByRole("dialog", { name: "저장하지 않고 나갈까요?" });
    await user.click(within(leave).getByRole("button", { name: "계속 작성" }));
    await user.click(screen.getByRole("button", { name: "“아침마다 속 편한 요거트” 묶음에서 빼기" }));
    await user.click(within(screen.getByRole("dialog", { name: "이 사례를 묶음에서 뺄까요?" })).getByRole("button", { name: "빼기" }));
    expect(await screen.findByText("묶인 사례 1건")).toBeInTheDocument();
    expect(screen.getByLabelText("해석")).toHaveValue("소화 증상을 개선하는 효과 같은 것"); // 빼도 쓰던 내용은 남는다
    await user.click(screen.getByRole("button", { name: "임시 저장" }));
    expect(await screen.findByText("임시 저장했습니다.")).toBeInTheDocument();
  });
});

describe("자료실: 사내 검토 규칙", () => {
  it("학습 자료에서 빼면 내려받기가 꺼진다", async () => {
    const user = userEvent.setup();
    const created: Blob[] = [];
    const createUrl = vi.spyOn(URL, "createObjectURL").mockImplementation((blob) => { created.push(blob as Blob); return "blob:x"; });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    renderLibrary("/library/rules");
    expect(await screen.findByRole("heading", { name: "AI 학습 자료에 규칙 1건이 들어 있습니다" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "학습 자료 내려받기" }));
    expect(await screen.findByText("학습 자료를 내려받았습니다. 규칙 1건이 들어 있습니다.")).toBeInTheDocument();
    expect(created).toHaveLength(1);
    await user.click(screen.getByRole("switch", { name: /AI 학습 자료 포함/ }));
    await user.click(within(screen.getByRole("dialog", { name: "AI 학습 자료에서 뺄까요?" })).getByRole("button", { name: "빼기" }));
    expect(await screen.findByRole("heading", { name: "AI 학습 자료에 규칙 0건이 들어 있습니다" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "학습 자료 내려받기" })).toBeDisabled();
    createUrl.mockRestore(); click.mockRestore();
  });

  it("규칙 상세는 해석·근거·변경 기록을 보여 준다", async () => {
    renderLibrary("/library/rules/bnd_002");
    expect(await screen.findByRole("heading", { name: "‘방부제 무첨가’은(는) 쓰지 않는 표현(으)로 봅니다" })).toBeInTheDocument();
    expect(screen.getByText("이 표현이 나오면 부적합으로 봅니다.")).toBeInTheDocument();
    expect(screen.getByText(/법무 담당자 A가 규칙으로 등록했습니다/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "규칙으로 등록" })).not.toBeInTheDocument();
  });
});

describe("RestLibraryApi", () => {
  it("주소와 본문을 백엔드 규칙대로 보낸다", async () => {
    const bundle = { bundleId: "bnd_1", name: "속 편한", cases: [], events: [] };
    const request = vi.fn().mockResolvedValue({ data: bundle });
    const api = new RestLibraryApi({ request, requestBlob: vi.fn() } as unknown as RestClient);
    request.mockResolvedValueOnce({ data: { items: [], total: 0 } });
    await api.searchLaws("제5호 다목", "DECREE");
    expect(request).toHaveBeenLastCalledWith("library/laws?q=%EC%A0%9C5%ED%98%B8+%EB%8B%A4%EB%AA%A9&kind=DECREE");
    await api.registerBundle("bnd_1", { reason: "이유" });
    expect(request).toHaveBeenLastCalledWith("library/bundles/bnd_1/register", { method: "POST", body: { reason: "이유" } });
    await api.setTraining("bnd_1", false);
    expect(request).toHaveBeenLastCalledWith("library/rules/bnd_1", { method: "PATCH", body: { inTraining: false } });
    request.mockResolvedValueOnce({ data: { items: "x" } });
    await expect(api.listCases()).rejects.toMatchObject({ kind: "invalid-payload" });
  });
});
