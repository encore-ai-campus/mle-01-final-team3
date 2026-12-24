import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ChatPreviewPage } from "./ChatPreviewPage";

const opened = async (scenario?: string) => {
  const user = userEvent.setup();
  render(<ChatPreviewPage waitMs={5} />);
  if (scenario) await user.selectOptions(screen.getByLabelText(/다음 응답/), scenario);
  await user.click(screen.getByRole("button", { name: "AI 추천 요청" }));
  return user;
};
const ask = async (user: ReturnType<typeof userEvent.setup>, text: string) => { await user.type(screen.getByLabelText("메시지 입력"), `${text}{Enter}`); };
const copyBox = () => screen.getByLabelText("재심의할 문구");

describe("AI 추천 문구 창", () => {
  it("고른 문구를 직접 수정하고, 확인창을 거쳐 수정한 문구로 재심의한다", async () => {
    const user = await opened();
    expect(copyBox()).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "원재료" }));
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    await user.click(await screen.findByRole("button", { name: /^여주를 원료로 만든 여주즙/ }));
    expect(copyBox()).toHaveValue("여주를 원료로 만든 여주즙");
    await user.type(copyBox(), ", 하루 한 포");
    await user.click(screen.getByRole("button", { name: "이 문구로 재심의" }));
    const confirm = screen.getByRole("dialog", { name: "이 문구로 재심의하시겠습니까?" });
    expect(confirm).toHaveTextContent("직접 수정");
    await user.click(within(confirm).getByRole("button", { name: "재심의" }));
    expect(await screen.findByText("재심의를 요청했습니다: 여주를 원료로 만든 여주즙, 하루 한 포")).toBeInTheDocument();
  });

  it("고른 문구를 다시 누르면 선택이 풀리고, 고친 내용이 있으면 먼저 묻는다", async () => {
    const user = await opened();
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    const option = await screen.findByRole("button", { name: /^여주를 원료로/ });
    await user.click(option);
    expect(option).toHaveAttribute("aria-pressed", "true");
    await user.click(option);
    expect(option).toHaveAttribute("aria-pressed", "false");
    expect(copyBox()).toHaveValue("");
    expect(copyBox()).toBeDisabled();
    await user.click(option);
    await user.type(copyBox(), "!");
    await user.click(option);
    const ask = screen.getByRole("dialog", { name: "문구 선택을 해제할까요?" });
    await user.click(within(ask).getByRole("button", { name: "선택 해제" }));
    expect(copyBox()).toHaveValue("");
  });

  it("고른 문구를 바탕으로 다시 추천받으면 말풍선에 그 문구와 강조할 내용이 문장으로 나온다", async () => {
    const user = await opened();
    await user.click(screen.getByRole("button", { name: "원재료" }));
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    expect(await screen.findByText("원재료를 강조해줘")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: /^여주를 원료로 만든 여주즙/ }));
    await user.click(screen.getByRole("button", { name: "이어서 추천받기" }));
    await user.click(screen.getAllByRole("button", { name: "맛" }).at(-1)!);
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    expect(await screen.findByText("“여주를 원료로 만든 여주즙”을 바탕으로 만들어줘, 맛을 강조해줘")).toBeInTheDocument();
    expect(screen.queryByText(/바탕 문구:/)).not.toBeInTheDocument();
  });

  it("수정한 문구가 있을 때 다른 문구를 고르면 먼저 확인한다", async () => {
    const user = await opened();
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    await user.click(await screen.findByRole("button", { name: /^여주를 원료로/ }));
    await user.type(copyBox(), "!");
    await user.click(screen.getByRole("button", { name: /^쌉싸름한 여주의/ }));
    await user.click(screen.getByRole("button", { name: "계속 수정" }));
    expect(copyBox()).toHaveValue("여주를 원료로 만든 여주즙!");
    await user.clear(copyBox());
    expect(screen.getByRole("button", { name: "이 문구로 재심의" })).toBeDisabled();
  });

  it("부족한 정보를 한 번에 묻고, 입력하면 이어서 추천한다", async () => {
    const user = await opened();
    await user.click(screen.getByRole("button", { name: "제조 방식" }));
    await user.click(screen.getByRole("button", { name: "제품 특징" }));
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    await user.click(await screen.findByRole("button", { name: "입력하고 추천받기" }));
    expect(screen.getByText("제품 특징을 입력해 주세요.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("원산지·제조"), "국내 제조");
    await user.type(screen.getByLabelText("제품 특징"), "물을 넣지 않음");
    await user.click(screen.getByRole("button", { name: "입력하고 추천받기" }));
    expect(await screen.findByText(/추천 문구 3개입니다/)).toBeInTheDocument();
  });

  it("부족한 정보를 빼고도 추천받을 수 있다", async () => {
    const user = await opened("needs-info");
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    const skip = await screen.findByRole("button", { name: "이 내용 빼고 추천받기" });
    await user.selectOptions(screen.getByLabelText(/다음 응답/), "auto");
    await user.click(skip);
    expect(await screen.findByText(/추천 문구 3개입니다/)).toBeInTheDocument();
  });

  it("강조할 내용에 없는 정보를 빼도 같은 질문이 반복되지 않는다", async () => {
    const user = await opened("needs-info"); // 강조할 내용 없이도 제품 특징을 묻는 경우 (광고 원문의 주장)
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    await user.click(await screen.findByRole("button", { name: "이 내용 빼고 추천받기" }));
    expect(await screen.findByText(/추천 문구 3개입니다/)).toBeInTheDocument();
  });

  it("이어서 추천이 실패해도 이전 추천 문구를 쓸 수 있다", async () => {
    const user = await opened();
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    await screen.findByText(/추천 문구 3개입니다/);
    await user.selectOptions(screen.getByLabelText(/다음 응답/), "failed");
    await user.click(screen.getByRole("button", { name: "이어서 추천받기" }));
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    expect(await screen.findByText("일시적인 오류로 문구를 만들지 못했습니다.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^여주를 원료로/ }));
    expect(screen.getByRole("button", { name: "이 문구로 재심의" })).toBeEnabled();
    await user.selectOptions(screen.getByLabelText(/다음 응답/), "auto");
    await user.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(await screen.findByRole("button", { name: /^여주로 만든 여주즙/ })).toBeInTheDocument();
    expect(screen.queryByText("일시적인 오류로 문구를 만들지 못했습니다.")).not.toBeInTheDocument();
  });

  it("모두 탈락하면 이유를, 일부 탈락하면 통과한 문구와 이유를 보여준다", async () => {
    const user = await opened("unsafe");
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    expect(await screen.findByText("검증에서 제외한 문구 3개")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/다음 응답/), "partial");
    await user.click(screen.getByRole("button", { name: "다른 내용으로 추천받기" }));
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    expect(await screen.findByText(/추천 문구 2개입니다/)).toBeInTheDocument();
    expect(screen.getByText("검증에서 제외한 문구 1개")).toBeInTheDocument();
  });

  it("채팅 메시지는 서버로 보내지 않고 준비 중이라고 안내한다", async () => {
    const user = await opened();
    await ask(user, "위반 사유를 쉽게 설명해 줘");
    expect(screen.getByText("위반 사유를 쉽게 설명해 줘")).toBeInTheDocument();
    expect(screen.getByText(/아직 준비 중입니다/)).toBeInTheDocument();
    expect(screen.queryByText("문구를 생성하고 있습니다")).not.toBeInTheDocument();
    expect(screen.getByLabelText("메시지 입력")).toBeEnabled();
  });

  it("생성 중에는 안내·경과 시간과 함께 진행 단계를 차례로 보여준다", async () => {
    const user = userEvent.setup();
    render(<ChatPreviewPage waitMs={1000} />);
    await user.click(screen.getByRole("button", { name: "AI 추천 요청" }));
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    expect(screen.getByText("문구를 생성하고 있습니다")).toBeInTheDocument();
    expect(screen.getByText("0초 경과")).toBeInTheDocument();
    const steps = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(steps.map((item) => item.textContent)).toEqual(["요청 내용 확인", "위반 표현 확인", "문구 작성", "작성한 문구 검증"]);
    expect(steps[0]).toHaveAttribute("aria-current", "step");
    // 가짜 응답은 waitMs를 넷으로 나눠 단계를 알린다
    await waitFor(() => expect(screen.getByText("문구 작성").closest("li")).toHaveAttribute("aria-current", "step"));
    expect(steps[0]).toHaveAttribute("data-state", "done");
  });

  it("가드레일이 막으면 안내 카드를 보여주고, 다시 요청할 수 있다", async () => {
    const user = await opened("harmful");
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("부적절한 내용이 포함되어 있습니다");
    expect(screen.getByLabelText("메시지 입력")).toBeEnabled();
    expect(screen.getByRole("button", { name: "강조할 내용 고르기" })).toBeInTheDocument();
  });

  it("채팅은 추천 문구와 재심의할 문구를 바꾸지 않는다", async () => {
    const user = await opened("suggested");
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    await user.click(await screen.findByRole("button", { name: /^여주를 원료로/ }));
    await ask(user, "더 친근하게 다시 작성해 줘");
    expect(await screen.findByText(/아직 준비 중입니다/)).toBeInTheDocument();
    expect(screen.getAllByText(/추천 문구 3개입니다/)).toHaveLength(1);
    expect(copyBox()).toHaveValue("여주를 원료로 만든 여주즙");
  });

  it("제품 정보에 적은 개인정보도 막고 화면에 남기지 않는다", async () => {
    const user = await opened();
    await user.click(screen.getByRole("button", { name: "제품 특징" }));
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    await user.type(await screen.findByLabelText("제품 특징"), "문의 010-1234-5678");
    await user.click(screen.getByRole("button", { name: "입력하고 추천받기" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("개인정보가 포함되어 있습니다");
    expect(screen.getByText("개인정보가 포함된 입력이라 표시하지 않습니다.")).toBeInTheDocument();
    expect(screen.queryByText(/1234/)).not.toBeInTheDocument();
  });

  it("300자를 넘으면 보낼 수 없다", async () => {
    const user = await opened();
    await user.click(screen.getByLabelText("메시지 입력"));
    await user.paste("가".repeat(301));
    expect(screen.getByText("300자까지 입력할 수 있습니다. (현재 301자)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "보내기" })).toBeDisabled();
  });

  it("창을 닫았다 열어도 대화와 수정 중인 문구가 남는다", async () => {
    const user = await opened();
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    await user.click(screen.getByRole("button", { name: "창 닫기" }));
    await user.click(await screen.findByRole("button", { name: "추천 문구 보기" }));
    await user.click(screen.getByRole("button", { name: /^여주를 원료로/ }));
    await user.type(copyBox(), "!");
    await user.click(screen.getByRole("button", { name: "창 닫기" }));
    await user.click(screen.getByRole("button", { name: "추천 문구 보기" }));
    expect(copyBox()).toHaveValue("여주를 원료로 만든 여주즙!");
  });

  it("중지 버튼은 없고, 재심의 요청이 실패해도 문구가 남는다", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<ChatPreviewPage waitMs={1000} />);
    await user.click(screen.getByRole("button", { name: "AI 추천 요청" }));
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    expect(screen.getByText("창을 닫아도 계속 진행됩니다.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "중지" })).not.toBeInTheDocument();
    unmount();

    render(<ChatPreviewPage waitMs={5} />);
    await user.click(screen.getByLabelText("재심의 요청 실패"));
    await user.click(screen.getByRole("button", { name: "AI 추천 요청" }));
    await user.click(screen.getByRole("button", { name: /^(문구|선택 없이) 추천받기$/ }));
    await user.click(await screen.findByRole("button", { name: /^여주를 원료로/ }));
    await user.click(screen.getByRole("button", { name: "이 문구로 재심의" }));
    await user.click(screen.getByRole("button", { name: "재심의" }));
    await waitFor(() => expect(screen.getByText("재심의를 요청하지 못했습니다. 다시 시도해 주세요.")).toBeInTheDocument());
    expect(copyBox()).toHaveValue("여주를 원료로 만든 여주즙");
  });
});
