import { describe, expect, it } from "vitest";
import { generalFoodClaimReason } from "./candidateSafety";

describe("generalFoodClaimReason", () => {
  it("screens the two general food claims shown in the service", () => {
    expect(generalFoodClaimReason("건강한 생활 습관에 도움이 될 수 있습니다.", false)).not.toBeNull();
    expect(generalFoodClaimReason("피부 건강에 도움이 될 수 있는 성분이 포함되어 있습니다.", false)).not.toBeNull();
    expect(generalFoodClaimReason("건강한 피부를 위한 영양소가 함유되어 있습니다.", false)).not.toBeNull();
  });

  it("keeps a product description and does not apply the general food rule to health functional food", () => {
    expect(generalFoodClaimReason("여주를 원료로 만든 여주즙", false)).toBeNull();
    expect(generalFoodClaimReason("피부 건강에 도움이 될 수 있습니다.", true)).toBeNull();
  });
});
