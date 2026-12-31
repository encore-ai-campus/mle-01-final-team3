import { describe, expect, it } from "vitest";
import { pageItems } from "./Pagination";

describe("pageItems", () => {
  it("keeps first, last and neighbours, and folds the rest into a gap", () => {
    expect(pageItems(1, 11)).toEqual([1, 2, 3, 4, "gap", 11]);
    expect(pageItems(6, 11)).toEqual([1, "gap", 5, 6, 7, "gap", 11]);
    expect(pageItems(11, 11)).toEqual([1, "gap", 8, 9, 10, 11]);
    expect(pageItems(2, 3)).toEqual([1, 2, 3]);
    expect(pageItems(4, 7)).toEqual([1, 2, 3, 4, 5, 6, 7]); // 한 쪽만 빠지면 "…" 대신 그 번호를 보여 준다
  });
});
