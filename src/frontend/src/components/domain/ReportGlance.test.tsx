import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { CheckFinding } from "../../types/domain";
import { violationPhrases } from "./evidenceFormat";
import { ReportGlance } from "./ReportGlance";

const finding = {
  id: "s1", severity: "violation-suspected", phrase: "광고 문구", reason: "근거", violationCode: "1-가",
  evidence: [{ label: "식품 등의 표시ㆍ광고에 관한 법률 시행령", source: "별표 1 / 원본 줄 18-19", chunkId: "law:1", href: "https://www.law.go.kr/x" }],
  referenceCases: [{ title: "부당광고 사례집", summary: "감기 예방 표현에 시정명령", caseRef: null, caseDate: null, url: "https://example.org/case.pdf" }],
} as unknown as CheckFinding;

describe("ReportGlance (12/31 B안)", () => {
  it("lists violation type, law titles that open the original, similar cases and legal check", async () => {
    const onOpenLaw = vi.fn();
    render(<ReportGlance findings={[finding]} legalCheckMessages={[]} onOpenLaw={onOpenLaw} />);
    expect(screen.getByText("위반 유형")).toBeInTheDocument();
    expect(screen.queryByText("판정")).not.toBeInTheDocument(); // 판정은 머리글에 있어 뺀다
    await userEvent.click(screen.getByRole("button", { name: /식품 등의 표시ㆍ광고에 관한 법률 시행령/ }));
    expect(onOpenLaw).toHaveBeenCalledWith("law:1");
    expect(screen.getByRole("link", { name: "부당광고 사례집" })).toHaveAttribute("href", "https://example.org/case.pdf");
    expect(screen.getByText("필요 없음")).toBeInTheDocument();
    expect(screen.queryByText(/18~19행/)).not.toBeInTheDocument();
  });

  it("shows legal check reasons and plain law names when the popup is not available", () => {
    render(<ReportGlance findings={[finding]} legalCheckMessages={["인용한 법령의 시행 상태를 확인할 수 없어 법무 검토가 필요합니다."]} />);
    expect(screen.getByText("필요")).toBeInTheDocument();
    expect(screen.getByText(/시행 상태를 확인할 수 없어/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /시행령/ })).not.toBeInTheDocument(); // 기존 법령 링크는 그 조항으로 가지 않아 쓰지 않는다
  });
});

describe("violationPhrases", () => {
  const text = "매일 한 포로 면역력 걱정 끝! 감기 예방에 탁월합니다.";
  it("takes quoted phrases that appear in the ad copy", () => {
    expect(violationPhrases(["'감기 예방'은 질병 예방 표현으로 별표 1 제1호에 해당한다."], text)).toEqual(["감기 예방"]);
  });
  it("skips reasons without quotes, phrases not in the copy, and quotes of the whole copy", () => {
    expect(violationPhrases(["질병 예방 효과를 표방한다."], text)).toEqual([]);
    expect(violationPhrases(["'독감 치료'라고 해 질병을 치료한다고 했다."], text)).toEqual([]);
    expect(violationPhrases([`「${text}」: '${text}'라고 해 질병 예방을 표방했다.`], text)).toEqual([]);
  });
});
