import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { SelectMenu } from "./SelectMenu";

const options = [{ value: "", label: "검토 단계: 전체" }, { value: "V1", label: "1차 심의" }, { value: "LEGAL", label: "법무 검토" }];
function Harness() {
  const [value, setValue] = useState("");
  return <><SelectMenu label="검토 단계" value={value} options={options} onChange={setValue} /><output>{value || "없음"}</output></>;
}

describe("SelectMenu", () => {
  it("opens the screen list, picks with a click, and closes", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: "검토 단계: 검토 단계: 전체" }));
    expect(screen.getByRole("listbox", { name: "검토 단계" })).toBeInTheDocument();
    await user.click(within(screen.getByRole("listbox", { name: "검토 단계" })).getByRole("option", { name: "법무 검토" }));
    expect(screen.getByText("LEGAL")).toBeInTheDocument();
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "검토 단계: 법무 검토" })).toHaveFocus();
  });

  it("moves with arrow keys, picks with Enter, and closes with Escape", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    screen.getByRole("button", { name: /검토 단계/ }).focus();
    await user.keyboard("{ArrowDown}{ArrowDown}{Enter}");
    expect(screen.getByText("V1")).toBeInTheDocument();
    await user.keyboard("{ArrowDown}{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(screen.getByText("V1")).toBeInTheDocument();
  });

  it("keeps the native select working for phones", async () => {
    render(<Harness />);
    await userEvent.setup().selectOptions(screen.getByRole("combobox", { name: "검토 단계" }), "V1");
    expect(screen.getByText("V1")).toBeInTheDocument();
  });

  it("drops the label prefix inside the open list but keeps it on the button", async () => {
    const user = userEvent.setup();
    render(<SelectMenu label="상태 필터" value="" options={[{ value: "", label: "상태: 전체" }, { value: "ON", label: "활성" }]} onChange={() => undefined} />);
    const button = screen.getByRole("button", { name: "상태 필터: 상태: 전체" });
    expect(button).toHaveTextContent("상태: 전체");
    await user.click(button);
    const listbox = screen.getByRole("listbox", { name: "상태 필터" });
    expect(within(listbox).getByRole("option", { name: "전체" })).toBeInTheDocument();
    expect(within(listbox).getByRole("option", { name: "활성" })).toBeInTheDocument();
  });
});
