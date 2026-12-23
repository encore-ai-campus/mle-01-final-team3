import { describe, expect, it } from "vitest";
import { cleanLawText, readableReason, caseFields } from "./evidenceFormat";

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
    // 12/23 새 청킹 자료에서 찾은 것
    expect(cleanLawText("품 목 표 시 된 양")).toBe("품 목 표시된 양");
    expect(cleanLawText("1. 표 시 대상 알레르기")).toBe("1. 표시 대상 알레르기");
    expect(cleanLawText("• 표 시 : 식품, • 광 고 : 라디오")).toBe("• 표시 : 식품, • 광고 : 라디오");
    expect(cleanLawText("⑤ 공 정거래위원회 는 표 시ㆍ광 고 가")).toBe("⑤ 공정거래위원회는 표시ㆍ광고가");
    expect(cleanLawText("1. 광 고물ㆍ광고시설물")).toBe("1. 광고물ㆍ광고시설물");
    expect(cleanLawText("좋은 광 고 문구")).toBe("좋은 광 고 문구"); // 확인 안 된 곳은 그대로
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

describe("caseFields", () => {
  it("labels each part of a guide case page", () => {
    const text = "02 식품등을 의약품으로\n인식할 우려가 있는 표시 또는 광고\n• 광고 매체 : 온라인\n• 부 당한 광고 문구\n- 탈모로 고민하지 마세요\n- 유전성 탈모 개선에 탁월한 효과\n• 행 정처분 : 영업정지 15일\n식품 등 부당한 광고 판단 안내서 l 33";
    expect(caseFields(text)).toEqual([
      { label: "부당 광고 유형", value: "식품등을 의약품으로 인식할 우려가 있는 표시 또는 광고", quotes: [] },
      { label: "광고 매체", value: "온라인", quotes: [] },
      { label: "부당한 광고 문구", value: "", quotes: ["탈모로 고민하지 마세요", "유전성 탈모 개선에 탁월한 효과"] },
      { label: "행정처분", value: "영업정지 15일", quotes: [] },
    ]);
  });
  it("drops the page header and notes, and ignores other texts", () => {
    const fields = caseFields("※ 행정처분은 영업자 기준\n01 질병 예방·치료에 효능이\n있는 것으로 인식할 우려가 있는 광고\n• 광고 매체 : 신문\n• 행 정처분 : 영업정지 2개월\n30 l 식품의약품안전처 사이버조사단");
    expect(fields?.[0]).toEqual({ label: "부당 광고 유형", value: "질병 예방·치료에 효능이 있는 것으로 인식할 우려가 있는 광고", quotes: [] });
    expect(fields?.at(-1)?.value).toBe("영업정지 2개월");
    expect(caseFields("○ ‘혈당 개선’ 표현 적발 (2024.01.02)")).toBeNull();
  });
});
