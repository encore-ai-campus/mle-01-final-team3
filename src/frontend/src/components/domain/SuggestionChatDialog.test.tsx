import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SuggestionChatDialog } from "./SuggestionChatDialog";

describe("stored suggestion display", () => {
  it("moves a screened candidate into excluded reasons while keeping two selectable items", () => {
    render(<SuggestionChatDialog open review={{
      title: "여주즙", version: 1, categoryLabel: "일반식품", healthFunctional: false,
      reviewedText: "혈당 관리에 도움을 주는 여주즙", findings: [], productInfo: {},
    }} api={{ send: vi.fn() }} onClose={vi.fn()} onRecheck={vi.fn()} history={[{
      runId: "run_1", canRecheck: true, request: { emphasis: [], baseCopy: null, productInfo: {} },
      result: { runStatus: "SUCCEEDED", runId: "run_1", suggestion: {
        outcome: "SUGGESTED", reason: "추천 결과", neededInfo: [], excluded: [], items: [
          { text: "여주를 원료로 만든 여주즙", reason: "원료 설명" },
          { text: "피부 건강에 도움이 될 수 있습니다.", reason: "문제 없습니다." },
          { text: "쌉싸름한 여주의 맛을 담은 여주즙", reason: "맛 설명" },
        ],
      } },
    }]} />);

    expect(screen.getByText(/추천 문구 2개입니다/)).toBeInTheDocument();
    expect(screen.getByText("검증에서 제외한 문구 1개")).toBeInTheDocument();
    expect(screen.getByText("효능으로 읽힐 수 있는 표현이 있습니다. (1개)")).toBeInTheDocument();
    const options = screen.getByRole("group", { name: "추천 문구" });
    expect(within(options).getAllByRole("button")).toHaveLength(2);
    expect(within(options).queryByText("피부 건강에 도움이 될 수 있습니다.")).not.toBeInTheDocument();
  });
});
