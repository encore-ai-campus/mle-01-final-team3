import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { FixtureCheckProvider } from "../api/checkProvider";
import { FixtureLibraryApi } from "../api/libraryFixture";
import { CheckFormPage } from "./CheckFormPage";
import { CheckResultPage } from "./CheckResultPage";

describe("CheckFormPage", () => {
  it("requires a product name, copy, category, and channel before starting a check", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><CheckFormPage provider={new FixtureCheckProvider()} /></MemoryRouter>);

    await user.click(screen.getByRole("button", { name: "심의 요청" }));

    expect(screen.getByRole("alert")).toHaveTextContent("제품명을 입력해 주세요.");
    expect(screen.getByRole("alert")).toHaveTextContent("광고 문구를 입력해 주세요.");
    expect(screen.getByRole("alert")).toHaveTextContent("식품 분류를 선택해 주세요.");
    expect(screen.getByRole("alert")).toHaveTextContent("게시 채널을 선택해 주세요.");
  });

  it("shows the company rules in use beside the form", async () => {
    render(<MemoryRouter><CheckFormPage provider={new FixtureCheckProvider()} library={new FixtureLibraryApi()} /></MemoryRouter>);
    expect(screen.getByRole("region", { name: "사내 규칙" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /R-1 일반식품에 면역 기능 표현 금지/ })).toBeInTheDocument();
  });

  it("shows recognition number only for functional food and clears it when category changes", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><CheckFormPage provider={new FixtureCheckProvider()} /></MemoryRouter>);

    await user.selectOptions(screen.getByRole("combobox", { name: /식품 분류/ }), "health-functional-food");
    await user.click(screen.getByText("추가 정보 (선택)"));
    const recognitionNo = screen.getByRole("textbox", { name: /기능성원료 인정번호/ });
    await user.type(recognitionNo, "제2023-40호");
    await user.selectOptions(screen.getByRole("combobox", { name: /식품 분류/ }), "general-food");
    expect(screen.queryByRole("textbox", { name: /기능성원료 인정번호/ })).not.toBeInTheDocument();
    await user.selectOptions(screen.getByRole("combobox", { name: /식품 분류/ }), "health-functional-food");
    expect(screen.getByRole("textbox", { name: /기능성원료 인정번호/ })).toHaveValue("");
  });

  it("shows the ingredient guide and optional net weight and shelf life fields", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><CheckFormPage provider={new FixtureCheckProvider()} /></MemoryRouter>);
    await user.click(screen.getByText("추가 정보 (선택)"));

    expect(screen.getByRole("textbox", { name: "원재료" })).toHaveAttribute("placeholder", "예: 대두(국산), 응고제");
    expect(screen.getByText("제품에 표시된 원재료를 첨가물과 원산지까지 모두 적어 주세요.")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "내용량" })).toHaveAttribute("placeholder", "예: 400g");
    expect(screen.getByRole("textbox", { name: "소비기한" })).toHaveAttribute("placeholder", "예: 제조일로부터 6개월");
  });

  it("limits main ingredients to 20 items of up to 100 characters", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><CheckFormPage provider={new FixtureCheckProvider()} /></MemoryRouter>);
    await user.click(screen.getByText("추가 정보 (선택)"));
    const ingredient = screen.getByRole("textbox", { name: /원재료/ });

    await user.click(ingredient);
    await user.paste(Array.from({ length: 21 }, (_, i) => `원료${i}`).join(","));
    await user.click(screen.getByRole("button", { name: "심의 요청" }));
    expect(screen.getByRole("alert")).toHaveTextContent("원재료는 20개까지 입력할 수 있습니다.");

    await user.clear(ingredient);
    await user.paste("가".repeat(101));
    await user.click(screen.getByRole("button", { name: "심의 요청" }));
    expect(screen.getByRole("alert")).toHaveTextContent("원재료는 하나에 100자까지 입력할 수 있습니다.");
  });

  it("moves to the result report after a fixture check starts", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/checks/new"]}>
        <Routes>
          <Route path="/checks/new" element={<CheckFormPage provider={new FixtureCheckProvider()} />} />
          <Route path="/checks/:checkId" element={<h1>검사 결과</h1>} />
        </Routes>
      </MemoryRouter>,
    );

    await user.type(screen.getByLabelText(/제품명/), "예시 광고");
    await user.type(screen.getByRole("textbox", { name: /광고 문구/ }), "예시 광고 문구");
    await user.selectOptions(screen.getByRole("combobox", { name: /식품 분류/ }), "general-food");
    await user.selectOptions(screen.getByRole("combobox", { name: /게시 채널/ }), "SNS");
    await user.click(screen.getByRole("button", { name: "심의 요청" }));

    expect(await screen.findByRole("heading", { name: "검사 결과" })).toBeInTheDocument();
  });

  it("keeps a compliant result available for a manual decision in the report", async () => {
    const user = userEvent.setup();
    const provider = new FixtureCheckProvider();
    const performMarketingAction = vi.spyOn(provider, "performMarketingAction");
    render(<MemoryRouter initialEntries={["/checks/new"]}><Routes><Route path="/checks/new" element={<CheckFormPage provider={provider} />} /><Route path="/checks/:checkId" element={<CheckResultPage provider={provider} />} /><Route path="/reviews" element={<h1>검토함</h1>} /></Routes></MemoryRouter>);

    await user.type(screen.getByLabelText(/제품명/), "안전 광고");
    await user.type(screen.getByRole("textbox", { name: /광고 문구/ }), "건강한 생활에 도움을 줄 수 있어요");
    await user.selectOptions(screen.getByRole("combobox", { name: /식품 분류/ }), "general-food");
    await user.selectOptions(screen.getByRole("combobox", { name: /게시 채널/ }), "SNS");
    await user.click(screen.getByRole("button", { name: "심의 요청" }));

    expect(await screen.findByRole("heading", { name: "[마케팅]광고 문구 검토 보고서", level: 2 })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "법무팀 검토 요청" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "검토 보고서 보기" })).toHaveAttribute("href", "/reviews/fixture-review-1");
    expect(performMarketingAction).not.toHaveBeenCalled();
  });

  it("accepts an allowed attachment and displays the selected file", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><CheckFormPage provider={new FixtureCheckProvider()} /></MemoryRouter>);
    const file = new File(["광고 문서"], "광고문서.pdf", { type: "application/pdf" });

    await user.upload(screen.getByLabelText("첨부 파일"), file);

    expect(screen.getByText("광고문서.pdf")).toBeInTheDocument();
  });

  it("accepts only PDF, DOCX, and XLSX attachments", async () => {
    const user = userEvent.setup({ applyAccept: false });
    render(<MemoryRouter><CheckFormPage provider={new FixtureCheckProvider()} /></MemoryRouter>);
    const input = screen.getByLabelText("첨부 파일") as HTMLInputElement;
    expect(input.accept).toBe(".pdf,.docx,.xlsx");
    await user.upload(input, new File(["text"], "근거.txt", { type: "text/plain" }));
    expect(screen.getByRole("alert")).toHaveTextContent("첨부할 수 없는 형식");
    expect(screen.queryByText("근거.txt")).not.toBeInTheDocument();
    await user.upload(input, new File(["word"], "근거.docx", { type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" }));
    expect(screen.getByText("근거.docx")).toBeInTheDocument();
  });

  it("rejects attachments over 10MB in total", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><CheckFormPage provider={new FixtureCheckProvider()} /></MemoryRouter>);
    const largeFile = new File([new Uint8Array(10 * 1024 * 1024 + 1)], "large.pdf", { type: "application/pdf" });
    await user.upload(screen.getByLabelText("첨부 파일"), largeFile);
    expect(screen.getByRole("alert")).toHaveTextContent("합계 10MB");
    expect(screen.queryByText("large.pdf")).not.toBeInTheDocument();
  });
});
