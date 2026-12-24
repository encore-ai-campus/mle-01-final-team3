import { describe, expect, it } from "vitest";
import { matchesSearch } from "./hangulSearch";

describe("matchesSearch", () => {
  it("matches while a Korean syllable is still being typed", () => {
    expect(matchesSearch("홍삼 스틱", "ㅎ")).toBe(true);
    expect(matchesSearch("홍삼 스틱", "호")).toBe(true);
    expect(matchesSearch("홍삼 스틱", "홍ㅅ")).toBe(true);
    expect(matchesSearch("닭가슴살", "달")).toBe(true);
    expect(matchesSearch("홍삼 스틱", "홍차")).toBe(false);
  });
  it("ignores case and empty queries", () => {
    expect(matchesSearch("Vita C", "vita")).toBe(true);
    expect(matchesSearch(undefined, "")).toBe(true);
    expect(matchesSearch(undefined, "a")).toBe(false);
  });
});
