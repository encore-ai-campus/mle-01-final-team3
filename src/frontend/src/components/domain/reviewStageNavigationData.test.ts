import { describe, expect, it } from "vitest";
import { reportStagesForReport } from "./reviewStageNavigationData";
import type { ReviewReport } from "../../types/domain";

describe("report stage navigation", () => {
  it("includes the current backend report stage", () => {
    const report: ReviewReport = {
      stage: "second-review",
      title: "2차 보고서",
      summary: "재심의 결과",
      sections: [],
      references: [],
    };

    expect(reportStagesForReport(report)).toEqual(["second-review"]);
  });
});
