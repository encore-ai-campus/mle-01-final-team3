import { describe, expect, it } from "vitest";
import { reportFilename } from "./reportFormat";

describe("PDF 파일 이름", () => {
  const day = new Date(2026, 11, 23);
  it("제품명_보고서 종류_버전_날짜", () => {
    expect(reportFilename("새봄 녹즙", 2, false, day)).toBe("새봄 녹즙_AI심의보고서_v2_20261223.pdf");
    expect(reportFilename("새봄 녹즙", 1, true, day)).toBe("새봄 녹즙_법무검토보고서_v1_20261223.pdf");
  });
  it("파일 이름에 못 쓰는 글자는 _로 바꾼다", () => {
    expect(reportFilename("면역 <음료>/주스:1", 3, false, day)).toBe("면역 _음료__주스_1_AI심의보고서_v3_20261223.pdf");
  });
});
