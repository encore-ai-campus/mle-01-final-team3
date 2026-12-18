/** 이전 추천 결과에 저장된 긴 심의 문장을 화면용 짧은 사유로 바꾼다. */
export function displayExcludedReason(reason: string): string {
  if (!/^추천 문구 \d+/.test(reason) && reason.length <= 80) return reason;
  if (/혈당|효능|기능성|건강|체질|피부/.test(reason)) return "효능으로 읽힐 수 있는 표현이 있습니다.";
  if (/질병|치료|예방|의약/.test(reason)) return "질병의 예방·치료로 읽힐 수 있는 표현이 있습니다.";
  if (/원료|성분|함량|제조|확인되지/.test(reason)) return "확인되지 않은 제품 정보가 있습니다.";
  return "심의 기준에 맞지 않는 표현이 있습니다.";
}
