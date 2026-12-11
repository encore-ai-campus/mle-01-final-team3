import { describe, expect, it, vi } from "vitest";
import { parseOptionalCandidateAudit } from "./reviewFlowTypes";

describe("optional candidate audit", () => {
  it("drops invalid diagnostics and logs without throwing", () => {
    const warn = vi.spyOn(console,"warn").mockImplementation(() => {});
    try {
      expect(parseOptionalCandidateAudit({ rejectedCandidates:"invalid" },{})).toBeNull();
      expect(warn).toHaveBeenCalledWith(expect.stringContaining("candidate audit failed"));
      expect(parseOptionalCandidateAudit(null,{})).toBeNull();
    } finally {
      warn.mockRestore();
    }
  });
});
