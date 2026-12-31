import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SuggestionChatDialog } from "./SuggestionChatDialog";

describe("stored suggestion display", () => {
  it("shows two exclusion reasons when only one of three candidates remains", () => {
    render(<SuggestionChatDialog open review={{
      title: "여주즙", version: 1, categoryLabel: "일반식품", healthFunctional: false,
      reviewedText: "혈당 관리에 도움을 주는 여주즙", findings: [], productInfo: {},
    }} api={{ send: vi.fn() }} onClose={vi.fn()} onRecheck={vi.fn()} history={[{
      runId: "run_1", canRecheck: true, request: { emphasis: [], baseCopy: null, productInfo: {} },
      result: { runStatus: "SUCCEEDED", runId: "run_1", suggestion: {
        outcome: "SUGGESTED", reason: "추천 결과", neededInfo: [], excluded: [], items: [
          { text: "여주를 원료로 만든 여주즙", reason: "원료 설명" },
          { text: "피부 건강에 도움이 될 수 있습니다.", reason: "문제 없습니다." },
          { text: "건강한 피부를 위한 영양소가 함유되어 있습니다.", reason: "문제 없습니다." },
        ],
      } },
    }]} />);

    expect(screen.getByText(/추천 문구 1개입니다/)).toBeInTheDocument();
    expect(screen.getByText("검증에서 제외한 문구 2개")).toBeInTheDocument();
    expect(screen.getByText("효능으로 읽힐 수 있는 표현이 있어 검증에서 제외했습니다. (2개)")).toBeInTheDocument();
    const options = screen.getByRole("group", { name: "추천 문구" });
    expect(within(options).getAllByRole("button")).toHaveLength(1);
    expect(within(options).queryByText("피부 건강에 도움이 될 수 있습니다.")).not.toBeInTheDocument();
  });

  it("shows both reasons sent with one verified suggestion", () => {
    render(<SuggestionChatDialog open review={{
      title: "여주즙", version: 1, categoryLabel: "일반식품", healthFunctional: false,
      reviewedText: "혈당 관리에 도움을 주는 여주즙", findings: [], productInfo: {},
    }} api={{ send: vi.fn() }} onClose={vi.fn()} onRecheck={vi.fn()} history={[{
      runId: "run_2", canRecheck: true, request: { emphasis: [], baseCopy: null, productInfo: {} },
      result: { runStatus: "SUCCEEDED", runId: "run_2", suggestion: {
        outcome: "SUGGESTED", reason: "추천 결과", neededInfo: [],
        items: [{ text: "여주를 원료로 만든 여주즙", reason: "원료 설명" }],
        excluded: [{ reason: "효능으로 읽힐 수 있는 표현이 있습니다." },
                   { reason: "효능으로 읽힐 수 있는 표현이 있습니다." }],
      } },
    }]} />);

    expect(screen.getByText(/추천 문구 1개입니다/)).toBeInTheDocument();
    expect(screen.getByText("검증에서 제외한 문구 2개")).toBeInTheDocument();
    expect(screen.getByText("효능으로 읽힐 수 있는 표현이 있어 검증에서 제외했습니다. (2개)")).toBeInTheDocument();
  });
});

describe("missingInfo", () => {
  it("sends every info code without a value as skipped, keeping main ingredients the review already has", async () => {
    const { missingInfo } = await import("../../api/suggestionChat");
    expect(missingInfo({}, [])).toEqual(["MAIN_INGREDIENT", "APPROVED_FUNCTION", "PRODUCT_FEATURE", "INTAKE_METHOD", "ORIGIN_MANUFACTURING"]);
    expect(missingInfo({ PRODUCT_FEATURE: "바삭함" }, ["여주"])).toEqual(["APPROVED_FUNCTION", "INTAKE_METHOD", "ORIGIN_MANUFACTURING"]);
    expect(missingInfo({}, ["  "])).toContain("MAIN_INGREDIENT");
  });
});

describe("live suggestion progress", () => {
  it("shows drafts with their check state and the phrases being avoided", async () => {
    const resume = vi.fn((_runId: string, options: { onDraft?: (d: number) => void; onCheck?: (c: { current: number; text?: string; result: "CHECKING" | "PASSED" | "EXCLUDED" }) => void }) => {
      options.onDraft?.(3);
      options.onCheck?.({ current: 1, text: "여주로 만든 여주즙", result: "PASSED" });
      options.onCheck?.({ current: 2, result: "EXCLUDED" });
      options.onCheck?.({ current: 3, result: "CHECKING" });
      return new Promise<never>(() => undefined);
    });
    render(<SuggestionChatDialog open review={{
      title: "여주즙", version: 1, categoryLabel: "일반식품", healthFunctional: false,
      reviewedText: "혈당 관리에 도움을 주는 여주즙", productInfo: {},
      findings: [{ phrase: "혈당 관리에 도움을 주는 여주즙", reason: "'혈당 관리에 도움'이라고 해 질병 예방으로 오인될 수 있다.", basis: null }],
    }} api={{ send: vi.fn(), resume }} onClose={vi.fn()} onRecheck={vi.fn()} history={[{
      runId: "run_3", canRecheck: false, request: { emphasis: [], baseCopy: null, productInfo: {} }, result: null,
    }]} />);

    const drafts = await screen.findByRole("list", { name: "만드는 중인 문구" });
    const items = within(drafts).getAllByRole("listitem");
    expect(items.map((item) => item.getAttribute("data-check"))).toEqual(["PASSED", "EXCLUDED", "CHECKING"]);
    expect(within(items[0]).getByText("통과")).toBeInTheDocument();
    expect(within(items[0]).getByText("여주로 만든 여주즙")).toBeInTheDocument();
    expect(within(items[1]).getByText("제외")).toBeInTheDocument();
    expect(within(items[2]).getByText("검사 중")).toBeInTheDocument();
    expect(screen.getByText("이 내용은 빼고 만드는 중...")).toBeInTheDocument();
    expect(screen.getByText("혈당 관리에 도움")).toBeInTheDocument();
  });
});
