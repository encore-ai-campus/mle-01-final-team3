import { describe, expect, it } from "vitest";
import { cleanLawText, readableReason } from "./evidenceFormat";

describe("evidence text", () => {
  it("names the evidence in the AI reason the same way as the evidence card", () => {
    const evidence = [{ label: "식품 등의 표시ㆍ광고에 관한 법률 시행령", source: "별표 1 / 원본 줄 18-19" }];
    expect(readableReason("이는 법령 '별표 1 / 원본 줄 18-19'에 따라 불법적입니다.", evidence))
      .toBe("이는 법령 「식품 등의 표시ㆍ광고에 관한 법률 시행령」 별표 1 18~19행에 따라 불법적입니다.");
    expect(readableReason("근거는 별표 1 / 원본 줄 7-16", [])).toBe("근거는 별표 1 7~16행");
  });
  it("fixes only known spacing errors", () => {
    expect(cleanLawText("내용의 표 시ㆍ광고")).toBe("내용의 표시ㆍ광고");
    expect(cleanLawText("제7조 및 제9조에 따라 할 수 있다")).toBe("제7조 및 제9조에 따라 할 수 있다");
  });
});

describe("reference case helpers", () => {
  it("reads the page from an internal case id", async () => {
    const { casePage } = await import("./evidenceFormat");
    expect(casePage("fc1959b68d6d1e90:PG045:S0114")).toBe("45쪽");
    expect(casePage("R-2024-1")).toBe("");
  });
  it("detects OCR text broken into one or two words per line", async () => {
    const { isBrokenOcr } = await import("./evidenceFormat");
    expect(isBrokenOcr("사례\n녹차추출분말은체지방\n감소\n혈중\nI어희을\n'몽국\n칼슘은\n체중조절이나\n당뇨\nIo옮o\n효과\n초유는\n면역항체기")).toBe(true);
    expect(isBrokenOcr("○ 식품을 ‘치매예방’ 등 질병의 예방이나 치료에 효과가 있는 것처럼 광고 (2024.11.04. 보도)")).toBe(false);
  });
});
