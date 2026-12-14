/** 시행령 별표 1 행 번호 → "호-목" (data/agent_contract/annex1_violation_codes.json에서 만듦). 별표 행 번호는 원문 줄이 아니라서 이 표로 호·목을 찾는다 */
export const ANNEX1_DOC = "426e03491e10c123";
export const ANNEX1_ROWS: Record<string, string> = {
  "R002": "1",
  "R003": "1-가",
  "R004": "1-나",
  "R005": "1-다",
  "R006": "1-라",
  "R007": "2",
  "R008": "2-가",
  "R009": "2-나",
  "R010": "2-다",
  "R011": "2-라",
  "R012": "3",
  "R013": "3-가",
  "R014": "3-나",
  "R015": "3-다",
  "R016": "3-라",
  "R017": "4",
  "R018": "4-가",
  "R019": "4-나",
  "R020": "4-다",
  "R021": "4-라",
  "R022": "4-마",
  "R023": "5",
  "R024": "5-가",
  "R025": "5-나",
  "R026": "5-다",
  "R027": "5-라",
  "R028": "5-마",
  "R029": "5-바",
  "R030": "5-사",
  "R031": "5-아",
  "R032": "5-자",
  "R033": "5-차",
  "R034": "5-카",
  "R035": "6",
  "R036": "7",
  "R037": "7-가",
  "R038": "7-나",
  "R039": "8",
  "R040": "8-가",
  "R041": "8-나",
  "R042": "비고",
  "R043": "비고-1",
  "R044": "비고-2",
};

// 위반 유형 이름 (data/ontology_validation/law_violation_mapping.json, 백엔드 codes.py와 같은 코드)
export const violationNames: Record<string, string> = { "1-가": "질병·질병군 발생 예방 내용", "1-나": "질병·질병군 치료효과 내용", "1-다": "질병 징후·증상 예방·치료효과", "1-라": "질병정보 활용 질병 연관성 암시", "2-가": "의약품 전용 명칭(한약 처방명 포함) 사용", "2-나": "의약품에 포함된다는 내용", "2-다": "의약품 대체 가능 내용", "2-라": "의약품 효능·질병치료효과 증대 내용", "3": "건강기능식품 오인", "4-가": "허가·신고·보고 사항과 다른 표현", "4-나": "미인정 기능성 표현(건기식)", "4-다": "제2조 각 호 사항을 사실과 다르게 표현", "4-라": "신체 기능·작용·효과·효능 표현", "4-마": "수상·인증·보증·선정·특허 사실과 다른 표현", "5-가": "공인되지 않은 제조방법 연구·발견 인용", "5-나": "사료·원재료 효능을 식품 효능으로 오인", "5-다": "감사장·체험기·한방·특수제법 등 현혹", "5-라": "의사·약사·교수 등 보증·추천·사용 표현", "5-마": "외국어 남용 등 외국 제품·기술 제휴 혼동", "5-바": "조제유류 용기·포장 유아·여성 사진·그림", "5-사": "조제유류 모유 동등·우수 오인", "5-아": "인정사항 일부 삭제·변경으로 기능·효과 오인", "5-자": "미인정 기능성을 인정된 것처럼 표현", "5-차": "이온수·생명수·약수 등 추상적 용어", "5-카": "금지 식품첨가물 무첨가 강조로 오인", "6": "다른 업체·제품 비방", "7-가": "비교대상·기준·방법이 부적정한 비교", "7-나": "미사용 원재료·성분 강조로 간접 차별", "8": "사행심 조장·음란 표현", "법8-1-9": "타 물품 상호·상표·용기 오인·혼동", "법8-1-10": "심의 미이행 광고" };
/** 별표 1 호 이름 */
export const HO_NAMES: Record<string, string> = { "1": "질병 예방 및 치료", "2": "의약품으로 오인", "3": "건강기능식품으로 오인", "4": "거짓 및 과장", "5": "소비자 기만", "6": "다른 업체 비방", "7": "부당한 비교", "8": "사행심 조장 및 음란" };
const MOK = "가나다라마바사아자차카타파하";
export interface AnnexClause { ho: string; mok: string; code: string; note: boolean }
/** chunkId가 시행령 별표 1의 행이면 호·목을 돌려준다 */
export function annexClause(chunkId: string): AnnexClause | null {
  const [doc, annex, row] = chunkId.split(":");
  if (doc !== ANNEX1_DOC || annex !== "B001" || !row) return null;
  const code = ANNEX1_ROWS[row];
  if (!code) return null;
  if (code.startsWith("비고")) return { ho: code.split("-")[1] ?? "", mok: "", code, note: true };
  const [ho, mok = ""] = code.split("-");
  return { ho, mok: MOK.includes(mok) ? mok : "", code, note: false };
}
/** "별표 1 제5호 사목", "별표 1 제3호", "별표 1 비고" */
export function annexName(clause: AnnexClause): string {
  if (clause.note) return clause.ho ? `별표 1 비고 제${clause.ho}호` : "별표 1 비고";
  return `별표 1 제${clause.ho}호${clause.mok ? ` ${clause.mok}목` : ""}`;
}
/** 짧은 뜻: 목이면 위반 유형 이름, 호면 호 이름 */
export function annexTopic(clause: AnnexClause): string {
  if (clause.note) return "부당 광고로 보지 않는 예외";
  return (clause.mok ? violationNames[clause.code] : "") || HO_NAMES[clause.ho] || "";
}
