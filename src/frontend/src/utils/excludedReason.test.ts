import { describe, expect, it } from "vitest";
import { displayExcludedReason } from "./excludedReason";

describe("displayExcludedReason", () => {
  it("turns a stored review summary into a short reason", () => {
    expect(displayExcludedReason("추천 문구 1가 재심의에서 부적합으로 판정되었습니다. 혈당 관리 효능 표현이 남아 있습니다."))
      .toBe("효능으로 읽힐 수 있는 표현이 있습니다.");
  });

  it("keeps an already short reason", () => {
    expect(displayExcludedReason("확인되지 않은 제품 정보가 있습니다."))
      .toBe("확인되지 않은 제품 정보가 있습니다.");
  });
});
