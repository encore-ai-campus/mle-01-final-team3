import { describe, expect, it } from "vitest";
import { decidedInRange } from "./decidedRange";

describe("decidedInRange", () => {
  const now = new Date(2026, 11, 11, 12, 0).getTime();
  it("keeps everything when no period is chosen", () => {
    expect(decidedInRange(null, "", "", "", now)).toBe(true);
  });
  it("drops reports without an opinion once a period is chosen", () => {
    expect(decidedInRange(null, "TODAY", "", "", now)).toBe(false);
  });
  it("matches today, last 7 and 30 days", () => {
    expect(decidedInRange("2026-12-11T09:00:00+09:00", "TODAY", "", "", now)).toBe(true);
    expect(decidedInRange("2026-12-05T09:00:00+09:00", "LAST_7_DAYS", "", "", now)).toBe(true);
    expect(decidedInRange("2026-12-04T09:00:00+09:00", "LAST_7_DAYS", "", "", now)).toBe(false);
    expect(decidedInRange("2026-11-12T09:00:00+09:00", "LAST_30_DAYS", "", "", now)).toBe(true);
    expect(decidedInRange("2026-11-11T09:00:00+09:00", "LAST_30_DAYS", "", "", now)).toBe(false);
  });
  it("matches a chosen date range including both ends", () => {
    expect(decidedInRange("2026-12-01T09:00:00+09:00", "RANGE", "2026-12-01", "2026-12-03", now)).toBe(true);
    expect(decidedInRange("2026-12-03T23:00:00+09:00", "RANGE", "2026-12-01", "2026-12-03", now)).toBe(true);
    expect(decidedInRange("2026-12-04T00:00:00+09:00", "RANGE", "2026-12-01", "2026-12-03", now)).toBe(false);
    expect(decidedInRange("2026-11-01T00:00:00+09:00", "RANGE", "", "2026-12-03", now)).toBe(true);
  });
});
