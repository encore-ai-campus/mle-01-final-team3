import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { FixtureLibraryApi } from "../api/libraryFixture";
import { RestLibraryApi } from "../api/libraryApi";
import type { RestClient } from "../api/restClient";
import { ReviewToastProvider } from "../components/ui/ReviewToast";
import { LibraryPage } from "./LibraryPage";

function renderLibrary(api = new FixtureLibraryApi()) {
  render(<ReviewToastProvider><MemoryRouter initialEntries={["/library"]}><LibraryPage api={api} /></MemoryRouter></ReviewToastProvider>);
  return api;
}

describe("자료실: 처음 화면", () => {
  it("검색어가 없으면 조만 보이고, 화살표를 누르면 아래 항·호·목이 펼쳐진다", async () => {
    const user = userEvent.setup();
    const api = renderLibrary();
    expect(await screen.findByText(/현행 조·별표/)).toHaveTextContent("현행 조·별표 4개입니다. 화살표를 누르면 항·호·목이 펼쳐지고, 단어나 조문 번호로도 검색이 가능합니다.");
    expect(screen.getAllByRole("button", { name: /원문 보기/ })).toHaveLength(3); // 조만
    const law = screen.getByRole("region", { name: "식품 등의 표시ㆍ광고에 관한 법률" });
    expect(within(law).getByRole("button", { name: /^제8조 부당한/ })).toHaveClass("law-line--article"); // 조 줄은 옅은 띠
    expect(within(law).queryByRole("button", { name: /제1항.*원문 보기/ })).not.toBeInTheDocument();

    const children = vi.spyOn(api, "getLawChildren");
    const toggle = within(law).getByRole("button", { name: "제8조 아래 2개 펼치기" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    const item = await within(law).findByRole("button", { name: /제1항 제1호/ });
    expect(within(item).getByText("제1항 제1호")).toHaveClass("law-line__tail"); // 조 아래 번호는 회색 꼬리
    await user.click(screen.getByRole("button", { name: "제8조 아래 2개 접기" }));
    expect(within(law).queryByRole("button", { name: /제1항 제1호/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "제8조 아래 2개 펼치기" }));
    expect(children).toHaveBeenCalledTimes(1); // 다시 펼칠 때는 불러오지 않는다

    await user.click(screen.getByRole("button", { name: "더 보기 (3/4)" }));
    expect(await screen.findByRole("region", { name: "식품등의 부당한 표시 또는 광고의 내용 기준" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "고시" }));
    expect(await screen.findByText("1개", { selector: "b" })).toBeInTheDocument();
  });
});

describe("자료실: 검색 결과 (조문 한 줄씩)", () => {
  it("번호·제목·검색어 주변을 한 줄로 보이고, 누르면 원문과 목차가 열린다", async () => {
    const user = userEvent.setup();
    const api = renderLibrary();
    await user.type(screen.getByRole("textbox", { name: "법령 검색" }), "체험기");
    await user.click(screen.getByRole("button", { name: "검색" }));
    expect(await screen.findByText("1건", { selector: "b" })).toBeInTheDocument();
    expect(screen.getByText("체험기", { selector: "mark" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /별표 1 제5호 다목/ }));
    const popup = await screen.findByRole("dialog", { name: "식품 등의 표시ㆍ광고에 관한 법률 시행령" });
    expect(await within(popup).findByText(/주문쇄도/)).toHaveClass("is-selected");
    // 목차를 누르면 서버에 다시 묻지 않고 바로 바뀐다
    const getLaw = vi.spyOn(api, "getLaw");
    await user.click(within(popup).getByRole("button", { name: "제3조제1항 부당한 표시 또는 광고의 내용" }));
    expect(within(popup).getByText(/구체적인 내용은 별표 1과 같다/)).toHaveClass("is-selected");
    expect(getLaw).not.toHaveBeenCalled();
  });

  it("더 보기·바로 찾기 해제·지우기·오류 안내", async () => {
    const user = userEvent.setup();
    const api = renderLibrary();
    await user.type(screen.getByRole("textbox", { name: "법령 검색" }), "광고{Enter}");
    expect(await screen.findByRole("button", { name: "더 보기 (3/10)" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "더 보기 (3/10)" }));
    expect(await screen.findAllByRole("button", { name: /원문 보기/ })).toHaveLength(6);

    await user.click(screen.getByRole("button", { name: "효과" }));
    expect(screen.getByRole("button", { name: "효과" })).toHaveAttribute("aria-pressed", "true");
    expect(await screen.findByText("1건", { selector: "b" })).toBeInTheDocument();
    api.failNext = "searchLaws";
    await user.click(screen.getByRole("button", { name: "고시" }));
    expect(await screen.findByText("법령 자료를 불러오지 못했습니다.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(await screen.findByText("찾는 조문이 없습니다.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "효과" })); // 다시 누르면 해제 → 전체
    expect(await screen.findByText(/현행 조·별표/)).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "법령 검색" })).toHaveValue("");
    await user.type(screen.getByRole("textbox", { name: "법령 검색" }), "체험기{Enter}");
    await user.click(await screen.findByRole("button", { name: "검색어 지우기" }));
    expect(await screen.findByText(/현행 조·별표/)).toBeInTheDocument();
  });
});

describe("RestLibraryApi", () => {
  it("주소를 백엔드 규칙대로 만들고 형식이 틀리면 알린다", async () => {
    const request = vi.fn().mockResolvedValue({ data: { items: [], total: 0 } });
    const api = new RestLibraryApi({ request } as unknown as RestClient);
    await api.searchLaws("제5호 다목", "DECREE");
    expect(request).toHaveBeenLastCalledWith("library/laws?q=%EC%A0%9C5%ED%98%B8+%EB%8B%A4%EB%AA%A9&kind=DECREE");
    await api.searchLaws("효과", undefined, 30);
    expect(request).toHaveBeenLastCalledWith("library/laws?q=%ED%9A%A8%EA%B3%BC&offset=30");
    request.mockResolvedValueOnce({ data: { provision: {}, rows: [] } });
    await api.getLaw("a:b/c");
    expect(request).toHaveBeenLastCalledWith("library/laws/a%3Ab%2Fc");
    request.mockResolvedValueOnce({ data: { items: [] } });
    await api.getLawChildren("a:b");
    expect(request).toHaveBeenLastCalledWith("library/laws/a%3Ab/children");
    request.mockResolvedValueOnce({ data: { items: "x" } });
    await expect(api.searchLaws("효과")).rejects.toMatchObject({ kind: "invalid-payload" });
  });
});
