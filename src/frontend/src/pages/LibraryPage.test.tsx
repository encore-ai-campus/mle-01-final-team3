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

describe("자료실: 법령 원문 검색", () => {
  it("검색 결과를 누르면 같은 조·별표 원문과 목차가 열린다", async () => {
    const user = userEvent.setup();
    renderLibrary();
    expect(screen.getByText("찾을 단어나 조문 번호를 입력해 주세요.")).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "법령 검색" }), "체험기");
    await user.click(screen.getByRole("button", { name: "검색" }));
    expect(await screen.findByText("1건")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /별표 1 제5호 다목/ }));
    const popup = await screen.findByRole("dialog", { name: "식품 등의 표시ㆍ광고에 관한 법률 시행령" });
    expect(await within(popup).findByText(/주문쇄도/)).toHaveClass("is-selected");
    expect(within(popup).getByText(/이온수, 생명수/)).not.toHaveClass("is-selected"); // 같은 별표의 다른 줄도 함께 보인다
    expect(within(popup).getByRole("button", { name: "조문 복사" })).toBeInTheDocument();
    expect(within(popup).queryByRole("button", { name: "사례 묶음에 근거로 추가" })).not.toBeInTheDocument();
  });

  it("결과가 없거나 불러오지 못하면 안내", async () => {
    const user = userEvent.setup();
    const api = renderLibrary();
    await user.click(screen.getByRole("button", { name: "제5호" }));
    expect(await screen.findByText("2건")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "고시" }));
    expect(await screen.findByText("찾는 조문이 없습니다.")).toBeInTheDocument();
    api.failNext = "searchLaws";
    await user.click(screen.getByRole("button", { name: "전체" }));
    expect(await screen.findByText("법령 자료를 불러오지 못했습니다.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(await screen.findByText("2건")).toBeInTheDocument();
  });
});

describe("RestLibraryApi", () => {
  it("주소를 백엔드 규칙대로 만들고 형식이 틀리면 알린다", async () => {
    const request = vi.fn().mockResolvedValue({ data: { items: [], total: 0 } });
    const api = new RestLibraryApi({ request } as unknown as RestClient);
    await api.searchLaws("제5호 다목", "DECREE");
    expect(request).toHaveBeenLastCalledWith("library/laws?q=%EC%A0%9C5%ED%98%B8+%EB%8B%A4%EB%AA%A9&kind=DECREE");
    request.mockResolvedValueOnce({ data: { provision: {}, group: [], toc: [] } });
    await api.getLaw("a:b/c");
    expect(request).toHaveBeenLastCalledWith("library/laws/a%3Ab%2Fc");
    request.mockResolvedValueOnce({ data: { items: "x" } });
    await expect(api.searchLaws("효과")).rejects.toMatchObject({ kind: "invalid-payload" });
  });
});
