import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { FixtureLibraryApi } from "../../api/libraryFixture";
import { RestLibraryApi } from "../../api/libraryApi";
import type { RestClient } from "../../api/restClient";
import { RulesInUse } from "./RulesInUse";

describe("사용 중인 사내 규칙 (마케팅 읽기 전용)", () => {
  it("승인된 규칙만 보이고, 승인 대기 초안은 보이지 않는다", async () => {
    render(<RulesInUse api={new FixtureLibraryApi()} variant="page" />);
    const row = await screen.findByRole("button", { name: /R-1 일반식품에 면역 기능 표현 금지 일반식품/ });
    // 처음엔 한 줄로 접혀 있고, 누르면 피할 표현·근거 조문이 펼쳐진다
    expect(row).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("면역력 강화")).not.toBeInTheDocument();
    await userEvent.click(row);
    expect(within(row.closest("li")!).getByText("면역력 강화")).toBeInTheDocument();
    expect(screen.queryByText("이유")).not.toBeInTheDocument(); // 사례 이야기라 마케팅에는 안 보여 준다
    expect(screen.queryByText("일반식품에 소화 기능을 암시하는 표현 금지")).not.toBeInTheDocument(); // 초안
    expect(screen.getAllByRole("button")).toHaveLength(1); // 고치기·끄기 없음
  });

  it("불러오지 못하면 다시 시도할 수 있다", async () => {
    const api = new FixtureLibraryApi();
    api.failNext = "listRulesInUse";
    render(<RulesInUse api={api} variant="page" />);
    await userEvent.click(await screen.findByRole("button", { name: "다시 시도" }));
    expect(await screen.findByText("일반식품에 면역 기능 표현 금지")).toBeInTheDocument();
  });

  it("REST 주소는 library/rules-in-use", async () => {
    const request = vi.fn().mockResolvedValue({ data: { rules: [] } });
    expect(await new RestLibraryApi({ request } as unknown as RestClient).listRulesInUse()).toEqual([]);
    expect(request.mock.calls[0][0]).toBe("library/rules-in-use");
  });
});
