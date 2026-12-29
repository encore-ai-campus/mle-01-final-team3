/** 업무 현황의 [서비스 안내서] 팝업 내용 (시안 MB-40-1, LB-49-1의 12/29 흐름 수정본).
 *  흐름도 좌표는 시안 그대로다 (가로 1054px 판 위의 px). 화면이 좁으면 가로로 스크롤한다. */

export type GuideRole = "MARKETING" | "LEGAL";
/** me: 내가 할 일(남색), ai: AI가 하는 일(연한 파랑), team: 다른 팀이 하는 일(흰색) */
export type GuideNodeKind = "me" | "ai" | "team";

export interface GuideNode { x: number; y: number; w: number; h: number; kind: GuideNodeKind; actor: string; title: string; desc: string }
export interface GuideDecision { x: number; y: number; w: number; h: number; text: string }
/** d는 화살표 상자(x, y, w, h) 안의 좌표. label이 비어 있으면 화면 읽기 프로그램에 읽히지 않는 이음선 */
export interface GuideArrow { x: number; y: number; w: number; h: number; d: string; head: boolean; label: string }
export interface GuideLabel { x: number; y: number; w: number; center: boolean; text: string }
export interface GuideNote { x: number; y: number; w: number; strong: string; text: string }

export interface ServiceGuide {
  title: string;
  description: string;
  flowTitle: string;
  flowHeight: number;
  nodes: GuideNode[];
  decisions: GuideDecision[];
  arrows: GuideArrow[];
  labels: GuideLabel[];
  notes: GuideNote[];
  steps: { title: string; body: string; note: string }[];
  terms: { term: string; desc: string }[];
  situations: { situation: string; action: string }[];
}

export const FLOW_WIDTH = 1054;

export const serviceGuides: Record<GuideRole, ServiceGuide> = {
  MARKETING: {
    title: "마케팅팀 서비스 안내서",
    description: "광고 문구를 올리기 전에, 문제가 될 표현이 없는지 미리 확인하는 방법입니다.",
    flowTitle: "광고 문구 하나가 완료되기까지",
    flowHeight: 316,
    nodes: [
      { x: 0, y: 24, w: 168, h: 96, kind: "me", actor: "나", title: "문구 넣기", desc: "제품명과 광고 문구" },
      { x: 222, y: 24, w: 168, h: 96, kind: "ai", actor: "AI", title: "AI 심의", desc: "법령과 사례로 확인" },
      { x: 666, y: 24, w: 168, h: 96, kind: "team", actor: "법무팀", title: "의견 보내기", desc: "판정 없이 의견만 전달" },
      { x: 886, y: 24, w: 168, h: 96, kind: "me", actor: "나", title: "게시 및 완료", desc: "최종 결정은 사람이" },
      { x: 432, y: 216, w: 184, h: 88, kind: "me", actor: "나", title: "재심의 또는 심의 취소", desc: "둘 중 하나를 선택" },
    ],
    decisions: [
      { x: 444, y: 16, w: 160, h: 112, text: "결과는?" },
    ],
    arrows: [
      { x: 168, y: 68, w: 53, h: 8, d: "M 0 4 L 49 4", head: true, label: "문구 넣기에서 AI 심의로" },
      { x: 390, y: 68, w: 53, h: 8, d: "M 0 4 L 49 4", head: true, label: "AI 심의에서 결과 확인으로" },
      { x: 604, y: 68, w: 61, h: 8, d: "M 0 4 L 57 4", head: true, label: "적합이면 법무팀 의견 보내기로" },
      { x: 834, y: 68, w: 51, h: 8, d: "M 0 4 L 47 4", head: true, label: "법무팀 의견에서 게시 및 완료로" },
      { x: 520, y: 128, w: 8, h: 87, d: "M 4 0 L 4 83", head: true, label: "부적합이면 재심의 또는 취소로" },
      { x: 306, y: 256, w: 126, h: 8, d: "M 126 4 L 0 4", head: false, label: "" },
      { x: 302, y: 121, w: 8, h: 139, d: "M 4 139 L 4 4", head: true, label: "재심의를 고르면 다시 AI 심의로" },
      { x: 746, y: 120, w: 8, h: 140, d: "M 4 0 L 4 140", head: false, label: "" },
      { x: 617, y: 256, w: 133, h: 8, d: "M 133 4 L 4 4", head: true, label: "고칠 점이 있으면 재심의 또는 취소로" },
    ],
    labels: [
      { x: 614, y: 44, w: 36, center: true, text: "적합" },
      { x: 536, y: 163, w: 48, center: false, text: "부적합" },
      { x: 318, y: 232, w: 100, center: false, text: "재심의" },
      { x: 762, y: 182, w: 110, center: false, text: "고칠 점이 있으면" },
    ],
    notes: [],
    steps: [
      { title: "광고 문구를 넣습니다", body: "[검토하기]에서 제품명, 식품 분류, 게시 채널, 광고 문구를 적고 [심의 요청]을 누릅니다.", note: "식품 분류에 따라 지켜야 할 법이 달라집니다. 건강기능식품인지 꼭 확인합니다." },
      { title: "AI 심의 결과를 봅니다", body: "결과는 [검토함]에 자동으로 저장됩니다. 적합이면 법무팀으로 넘어갑니다.", note: "부적합이면 어떤 표현이 왜 문제인지 보고서에 나옵니다." },
      { title: "부적합이면 재심의와 취소 중에 고릅니다", body: "계속 쓸 광고라면 [AI 추천 요청]을 눌러 고쳐 쓴 문구를 확인하고, 그 문구로 재심의합니다.", note: "쓰지 않을 광고라면 [심의 취소]를 누릅니다. 취소한 심의는 다시 진행할 수 없습니다." },
      { title: "법무팀 의견을 보고 결정합니다", body: "법무팀은 적합, 부적합을 판정하지 않고 의견만 보냅니다. 그대로 써도 되면 [게시 및 완료]를, 고쳐야 하면 [AI 추천 요청]을 누릅니다.", note: "최종 결정은 마케팅 담당자가 합니다." },
    ],
    terms: [
      { term: "적합", desc: "AI가 문제 될 표현을 찾지 못했다는 뜻입니다. 법무팀이 한 번 더 보고 의견을 보냅니다." },
      { term: "부적합", desc: "AI가 보기에 그대로 쓰면 문제가 될 수 있는 문구입니다. 재심의하거나 취소할 수 있습니다." },
      { term: "법무 검토 필요", desc: "AI가 혼자 판단하기 어려워 법무팀이 봐야 하는 문구입니다. 판정 옆에 표시됩니다." },
      { term: "법무팀 의견", desc: "적합, 부적합 판정이 아니라, 결정할 때 참고하는 조언입니다." },
      { term: "재심의", desc: "고친 문구로 AI 심의를 한 번 더 받는 것입니다." },
      { term: "검토함", desc: "내가 요청한 심의 결과와 법무팀 의견이 모이는 곳입니다." },
    ],
    situations: [
      { situation: "부적합 사유 확인", action: "보고서의 문제 표현과 근거에서 확인합니다. 수정 방향은 [AI 추천 요청]으로 볼 수 있습니다." },
      { situation: "같은 표현으로 부적합 반복", action: "[검토함]에서 지난 보고서를 열어 문제가 된 표현을 비교합니다." },
      { situation: "사용 가능한 표현인지 불확실", action: "문구 그대로 심의를 요청합니다. AI 심의 후 적합이면 법무팀이 검토합니다." },
      { situation: "법무팀 의견 대기", action: "[검토함]에서 진행 상태를 확인합니다. 의견이 등록되면 알림이 발송됩니다." },
      { situation: "화면 오류, 접속 장애", action: "오류 화면과 발생 시각을 관리자에게 전달합니다." },
    ],
  },
  LEGAL: {
    title: "법무팀 서비스 안내서",
    description: "AI가 먼저 살펴본 광고를 확인하고, 애매한 판단은 우리 회사 기준으로 남기는 방법입니다.",
    flowTitle: "보고서 접수부터 사내 규칙까지",
    flowHeight: 336,
    nodes: [
      { x: 0, y: 24, w: 170, h: 100, kind: "ai", actor: "AI", title: "보고서 접수", desc: "적합 건" },
      { x: 221, y: 24, w: 170, h: 100, kind: "me", actor: "나", title: "검토 시작", desc: "담당자로 지정됨" },
      { x: 442, y: 24, w: 170, h: 100, kind: "me", actor: "나", title: "근거 확인", desc: "조문, 사례, 탐색 과정" },
      { x: 663, y: 24, w: 170, h: 100, kind: "me", actor: "나", title: "검토 의견 전송", desc: "마케팅팀에 바로 전달" },
      { x: 884, y: 24, w: 170, h: 100, kind: "team", actor: "마케팅팀", title: "최종 결정", desc: "게시 또는 문구 수정" },
      { x: 442, y: 228, w: 170, h: 100, kind: "ai", actor: "자료실", title: "사례 모아보기", desc: "의견 보낸 건이 자동으로 모임" },
      { x: 221, y: 228, w: 170, h: 100, kind: "me", actor: "나", title: "사내 규칙 승인", desc: "우리 회사 해석을 정함" },
      { x: 0, y: 228, w: 170, h: 100, kind: "ai", actor: "AI", title: "보고서와 대조", desc: "규칙에 걸린 표현을 표시" },
    ],
    decisions: [],
    arrows: [
      { x: 170, y: 70, w: 50, h: 8, d: "M 0 4 L 46 4", head: true, label: "자동 접수에서 검토 시작으로" },
      { x: 391, y: 70, w: 50, h: 8, d: "M 0 4 L 46 4", head: true, label: "검토 시작에서 근거 확인으로" },
      { x: 612, y: 70, w: 50, h: 8, d: "M 0 4 L 46 4", head: true, label: "근거 확인에서 의견 전송으로" },
      { x: 833, y: 70, w: 50, h: 8, d: "M 0 4 L 46 4", head: true, label: "의견 전송에서 마케팅팀 결정으로" },
      { x: 523, y: 124, w: 229, h: 103, d: "M 225 0 L 225 52 L 4 52 L 4 99", head: true, label: "검토 의견 전송에서 사례 모아보기로" },
      { x: 392, y: 274, w: 50, h: 8, d: "M 50 4 L 4 4", head: true, label: "사례 모아보기에서 사내 규칙 승인으로" },
      { x: 171, y: 274, w: 50, h: 8, d: "M 50 4 L 4 4", head: true, label: "사내 규칙 승인에서 보고서와 대조로" },
      { x: 81, y: 125, w: 8, h: 103, d: "M 4 103 L 4 4", head: true, label: "보고서와 대조에서 다음 접수로" },
    ],
    labels: [
      { x: 580, y: 154, w: 100, center: false, text: "의견을 보내면" },
      { x: 97, y: 168, w: 120, center: false, text: "다음 검토에 표시" },
    ],
    notes: [
      { x: 663, y: 240, w: 391, strong: "의견을 보내면 그 건의 검토는 끝납니다.", text: "아랫줄은 같은 고민을 반복하지 않도록, 애매했던 판단을 회사 기준으로 남기는 과정입니다." },
    ],
    steps: [
      { title: "접수된 보고서를 엽니다", body: "[검토함]에서 검토 대기 건을 열고 [검토 시작]을 누르면 담당자가 됩니다.", note: "다른 담당자가 맡은 건은 볼 수만 있습니다." },
      { title: "AI가 찾은 근거를 확인합니다", body: "적용 조문과 참고 사례를 봅니다. [AI 탐색 과정]에서 AI가 어떤 조문을 거쳐 판단했는지 볼 수 있습니다.", note: "조문 전체는 [자료실]의 법령 원문 검색에서 확인합니다." },
      { title: "검토 의견을 보냅니다", body: "의견은 마케팅 담당자에게 바로 전달됩니다.", note: "최종 판단은 마케팅 담당자가 합니다." },
      { title: "애매한 표현은 사내 규칙으로 남깁니다", body: "의견을 보낸 건 중 비슷한 표현이 쌓이면 AI가 사내 규칙 초안을 만듭니다. [사내 규칙]에서 확인하고 승인합니다.", note: "승인한 규칙은 이후 접수되는 보고서와 대조해 표시됩니다." },
    ],
    terms: [
      { term: "법무 검토 필요", desc: "AI 판단에 다시 볼 부분이 있어 사람의 판단이 필요한 건입니다. 판정 옆에 표시됩니다." },
      { term: "사례 모아보기", desc: "검토 의견을 보낸 광고를 한곳에 모은 것입니다." },
      { term: "사내 검토 규칙", desc: "법에 딱 정해지지 않은 표현을 우리 회사가 어떻게 볼지 정한 기준입니다." },
      { term: "규칙 초안", desc: "비슷한 사례를 보고 AI가 써 둔 규칙입니다. 승인해야 규칙이 됩니다." },
      { term: "AI 탐색 과정", desc: "AI가 결론까지 어떤 조문과 사례를 봤는지 보여 주는 기록입니다." },
    ],
    situations: [
      { situation: "AI 판단과 의견이 다른 경우", action: "검토 의견에 사유를 적어 전송합니다. 반복되는 표현은 사내 규칙 초안으로 만들어집니다." },
      { situation: "이전에 검토한 표현인지 확인", action: "[자료실 > 사례 모아보기]에서 표현을 검색해 지난 해석을 확인합니다." },
      { situation: "등록한 규칙의 사용 중지", action: "[사내 규칙]에서 규칙을 미사용으로 바꿉니다. 규칙과 등록 기록은 그대로 남습니다." },
      { situation: "팀 내 의견이 다른 경우", action: "[사내 규칙]에서 초안을 고쳐 승인하거나 버립니다." },
    ],
  },
};
