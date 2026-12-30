import { describe, expect, it } from "vitest";
import { splitIngredients } from "./ingredients";

describe("splitIngredients", () => {
  it("splits on commas outside brackets only", () => {
    expect(splitIngredients("대두(국산), 혼합제제(정제염, 탄산칼슘), 응고제")).toEqual(["대두(국산)", "혼합제제(정제염, 탄산칼슘)", "응고제"]);
    expect(splitIngredients("향료[바닐라, 우유], 설탕")).toEqual(["향료[바닐라, 우유]", "설탕"]);
    expect(splitIngredients("밀가루(밀: 미국산(일부, 호주산)), 정제수")).toEqual(["밀가루(밀: 미국산(일부, 호주산))", "정제수"]);
  });

  it("drops blanks and handles full-width commas", () => {
    expect(splitIngredients(" 홍삼 ,, 비타민C， ")).toEqual(["홍삼", "비타민C"]);
    expect(splitIngredients("")).toEqual([]);
  });

  it("does not get stuck when a closing bracket is missing", () => {
    expect(splitIngredients("대두(국산, 응고제")).toEqual(["대두(국산, 응고제"]);
    expect(splitIngredients("대두), 응고제")).toEqual(["대두)", "응고제"]);
  });
});
