import { describe, expect, it } from "vitest";
import { countNames, marketingName, nodeName, prettyText } from "./runEvents";

describe("marketing names", () => {
  const eco = "농림축산식품부 소관 친환경농어업 육성 및 유기식품 등의 관리ㆍ지원에 관한 법률 시행규칙";
  it("groups page and unnamed annex rows by document, keeps clauses", () => {
    const names = [
      { chunkId: "296150b7d07cdce2:B001:R052", label: "별표 1 / 원본 줄 207-208", title: eco },
      { chunkId: "296150b7d07cdce2:B015:R008", label: "별표 15 / 원본 줄 49-53", title: eco },
      { chunkId: "c6e1f86dbab0f4c7:PG111:S0464", label: "page 111, lines 1-1", title: "건강기능식품의 기준 및 규격" },
      { chunkId: "426e03491e10c123:B001:R030", label: "별표 1 / 원본 줄 84-85", title: "시행령" },
      { chunkId: "x:A021:I003", label: "제21조 제3호 가목", title: "축산물 위생관리법 시행령" },
    ].map((node) => marketingName(node));
    expect(countNames(names)).toEqual([`「${eco}」 2건`, "「건강기능식품의 기준 및 규격」", "「시행령」 별표 1 제5호 사목 ‘조제유류 모유 동등·우수 오인’", "「축산물 위생관리법 시행령」 제21조 제3호 가목"]);
  });
  it("reads case-file rows (record N): marketing groups by document, legal shows the case number", () => {
    const doc = "식품관련법 위반사례_식품안전나라";
    const cases = [4769, 4142, 1029].map((n) => ({ chunkId: `abc:R${n}`, label: `record ${n}`, title: doc }));
    expect(countNames(cases.map((node) => marketingName(node)))).toEqual([`「${doc}」 3건`]);
    expect(nodeName(cases[0])).toBe(`「${doc}」 4769번 사례`);
    expect(prettyText("record 802에서 연결")).toBe("802번 사례에서 연결");
  });
});
