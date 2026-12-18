/** 일반식품 추천에서 신체 기능에 도움을 준다고 읽힐 수 있는 표현을 걸러낸다. */
export function generalFoodClaimReason(text: string, healthFunctional: boolean): string | null {
  if (healthFunctional) return null;
  const claim = /(?:건강|피부|혈당|혈압|면역|체질|피로|소화|체중|수면|관절|기억력|혈행|장\s*건강|생활\s*습관).{0,32}(?:도움|유지|개선|증진|강화|회복|효과|효능|관리)/;
  const purpose = /(?:건강한\s*)?(?:피부|혈당|혈압|면역|체질|관절|장\s*건강).{0,16}위한/;
  return claim.test(text) || purpose.test(text) ? "효능으로 읽힐 수 있는 표현이 있습니다." : null;
}
