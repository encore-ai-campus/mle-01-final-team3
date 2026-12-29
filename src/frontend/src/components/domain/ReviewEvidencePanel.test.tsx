import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ReviewEvidencePanel } from "./ReviewEvidencePanel";
import type { CheckFinding, ReviewDetail } from "../../types/domain";

describe("ReviewEvidencePanel", () => {
  it("identifies 2025-60 source page as a sequence, not an original page", () => {
    const finding = { id: "s1", severity: "safe", phrase: "광고", reason: "근거", allowedCopy: null,
      alternatives: [], evidence: [{ label: "식품등의 표시기준", source: "page 23", href: null,
        documentId: "48310e25251a7f7a", chunkId: "48310e25251a7f7a:PG023:S0251", sourcePage: 23 }] } satisfies CheckFinding;
    render(<ReviewEvidencePanel detail={{ findings: [finding] } as unknown as ReviewDetail} />);
    expect(screen.getByText("자료 순번 23 (원문 쪽 아님)")).toBeInTheDocument();
    expect(screen.queryByText("23쪽")).not.toBeInTheDocument();
  });
  it("displays unverified validity on evidence", () => {
    const finding = { id: "s1", severity: "safe", phrase: "광고", reason: "근거", allowedCopy: null,
      alternatives: [], evidence: [{ label: "법령", source: "제1조", href: null,
        conditions: ["유효 여부 미확인"] }] } satisfies CheckFinding;
    render(<ReviewEvidencePanel detail={{ findings: [finding] } as unknown as ReviewDetail} />);
    expect(screen.getByText("유효 상태").parentElement).toHaveTextContent("유효 여부 미확인");
  });
  it("renders observed paths without chunk ids and hides them on old reports", () => {
    const finding = { id: "s1", severity: "safe", phrase: "광고", reason: "근거", allowedCopy: null,
      alternatives: [], evidence: [], evidencePaths: [{ originChunkId: "a", targetChunkId: "b", steps: [
        { kind: "SEARCH", id: "bm25", label: "BM25" },
        { kind: "CHUNK", id: "a", label: "별표 1" },
        { kind: "RELATION", id: "DEFINED_BY", label: "← 정의 조항" },
        { kind: "VIOLATION_TYPE", id: "3", label: "위반 유형 3" },
        { kind: "RELATION", id: "DEFINED_BY", label: "정의 조항 →" },
        { kind: "CHUNK", id: "b", label: "법 제8조" },
      ] }] } satisfies CheckFinding;
    const view = render(<ReviewEvidencePanel showPaths detail={{ findings: [finding] } as unknown as ReviewDetail} />);
    expect(screen.getByRole("list", { name: "근거 탐색 경로" })).toHaveTextContent("위반 유형 3");
    expect(screen.getByRole("list", { name: "근거 탐색 경로" })).toHaveTextContent("별표 1");
    // 12/24: 근거 조각 내부 번호는 글자로도, 마우스를 올려도 안 보인다
    expect(screen.queryByTitle("a")).not.toBeInTheDocument();
    view.rerender(<ReviewEvidencePanel showPaths detail={{ findings: [{ ...finding, evidencePaths: [] }] } as unknown as ReviewDetail} />);
    expect(screen.queryByRole("list", { name: "근거 탐색 경로" })).not.toBeInTheDocument();
    // 마케팅 화면(기본값)에서는 경로가 있어도 숨긴다
    view.rerender(<ReviewEvidencePanel detail={{ findings: [finding] } as unknown as ReviewDetail} />);
    expect(screen.queryByRole("list", { name: "근거 탐색 경로" })).not.toBeInTheDocument();
  });
  it("shows violation code, law details, and reference cases while omitting null fields", () => {
    const finding = {
      id: "s1",
      severity: "violation-suspected",
      phrase: "면역력 개선",
      reason: "일반식품 기능성 표현",
      allowedCopy: null,
      alternatives: [],
      violationCode: "3",
      evidence: [
        { label: "식품 법령", source: "제8조 제1항", href: null, lawText: "법령 원문", noticeNo: null, effectiveDate: null },
        { label: "고시", source: "별표 1", href: "https://example.invalid/law", sourcePage: 12, sourceSpan: "3~5행", documentVersion: "2026-11판" },
      ],
      referenceCases: [{ title: "참고 사례", summary: "시정명령", caseRef: null, caseDate: null, url: null }],
    } satisfies CheckFinding;

    render(<ReviewEvidencePanel detail={{ findings: [finding] } as unknown as ReviewDetail} />);

    expect(document.querySelector(".evidence-card__violation")).toHaveTextContent("위반 유형 3 건강기능식품 오인"); // 번호 옆에 별표 1 이름
    // 사례는 Agent가 검색으로 붙인 것이라 판정 근거가 아님을 적는다
    expect(screen.getByRole("heading", { name: "비슷한 사례" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "비슷한 사례" }).querySelector(".info-tip")).toHaveAttribute("data-tip", "검색으로 찾은 비슷한 사례로, 판정 근거는 아닙니다"); // 제목 옆 ⓘ
    expect(screen.getByText("법령 원문")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "고시" })).toHaveAttribute("href", "https://example.invalid/law");
    expect(screen.getByText("별표 1, 3~5행, 12쪽")).toBeInTheDocument();
    expect(screen.getByText("2026-11판")).toBeInTheDocument();
    expect(screen.getByText("참고 사례")).toBeInTheDocument(); // 사례 제목 (칸 제목은 "비슷한 사례")
    expect(screen.queryByText("고시", { selector: "b" })).not.toBeInTheDocument();
  });
  it("shows an administrative-disposition record (JSON row) as labeled fields without address or phone", () => {
    const row = { PRCSCITYPOINT_BSSHNM: "가나식당", INDUTY_CD_NM: "휴게음식점", DSPS_DCSNDT: "20261021", DSPS_TYPECD_NM: "영업소폐쇄",
      VILTCN: "(20260826)시설물 전부 멸실", ADDR: "어느 시 어느 구 1", TELNO: "010-0000-0000", DSPSCN: "영업소폐쇄", LAWORD_CD_NM: "식품위생법 제36조(시설기준)" };
    const finding = { id: "s4", severity: "violation-suspected", phrase: "광고", reason: "근거", allowedCopy: null, alternatives: [], evidence: [],
      referenceCases: [{ title: "식품관련법 위반사례_식품안전나라", summary: JSON.stringify(row), caseRef: "abc:R004769", caseDate: null, url: null }] } satisfies CheckFinding;
    render(<ReviewEvidencePanel detail={{ findings: [finding] } as unknown as ReviewDetail} />);
    const fields = [...document.querySelectorAll(".evidence-case__fields > div")].map((div) => div.textContent);
    expect(fields).toEqual(["위반 내용시설물 전부 멸실 (2026.08.26 위반)", "처분영업소폐쇄", "근거 법령식품위생법 제36조(시설기준)", "처분일2026.10.21", "업종휴게음식점"]);
    expect(screen.queryByText(/PRCSCITYPOINT|어느 시|010-0000/)).not.toBeInTheDocument();
  });
  it("hides internal case IDs and folds long case summaries", async () => {
    const finding = { id: "s2", severity: "violation-suspected", phrase: "광고", reason: "근거", allowedCopy: null, alternatives: [], evidence: [],
      referenceCases: [{ title: "사례집", summary: "가".repeat(300), caseRef: "fdb75433e5ba9e14:PG020:S0085", caseDate: null, url: null }] } satisfies CheckFinding;
    render(<ReviewEvidencePanel detail={{ findings: [finding] } as unknown as ReviewDetail} />);
    expect(screen.queryByText(/fdb75433e5ba9e14/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "더보기" }));
    expect(screen.getByText("가".repeat(300), { exact: false })).toBeInTheDocument();
  });
  it("splits casebook summaries into items and shows the first three", async () => {
    const summary = "○ 치매예방 광고 (2024.11.04. 보도) ○ 탈모 예방 광고 ○ 다낭성 예방 광고 ○ 변비개선 광고 ○ 암예방 광고 - 14 -";
    const finding = { id: "s3", severity: "violation-suspected", phrase: "광고", reason: "근거", allowedCopy: null, alternatives: [], evidence: [],
      referenceCases: [{ title: "사례집", summary, caseRef: null, caseDate: null, url: null }] } satisfies CheckFinding;
    render(<ReviewEvidencePanel detail={{ findings: [{ ...finding, phrase: "변비개선에 좋은 차" }] } as unknown as ReviewDetail} />);
    // 처음엔 한 줄로 접혀 있다
    const toggle = screen.getByRole("button", { name: /사례 5건/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("치매예방 광고")).not.toBeInTheDocument();
    await userEvent.click(toggle);
    // 펼치면 광고 문구와 낱말이 겹치는 사례(변비개선)가 맨 위
    const items = [...document.querySelectorAll(".evidence-case__items li")].map((li) => li.textContent);
    expect(items[0]).toBe("변비개선 광고");
    expect(items).toHaveLength(5);
    expect(screen.getByText("(2024.11.04)", { exact: false })).toBeInTheDocument();
    expect(screen.queryByText(/- 14 -/)).not.toBeInTheDocument();
  });
  it("hides casebook cases from a chapter of another violation type", () => {
    const deceive = "5. 소비자를 기만하는 광고 ○ 체험기 광고 ○ 슈퍼푸드 광고";
    const slander = "6. 다른 업체나 다른 업체의 제품을 비방하는 표시 또는 광고 ○ 타사 제품은 화학 범벅 ○ 다른 제품과 달리";
    const base = { id: "s9", severity: "violation-suspected", phrase: "타사 제품과 달리", reason: "근거", allowedCopy: null, alternatives: [], evidence: [] } as const;
    const view = render(<ReviewEvidencePanel detail={{ findings: [{ ...base, violationCode: "6",
      referenceCases: [{ title: "사례집", summary: deceive, caseRef: null, caseDate: null, url: null }, { title: "사례집", summary: slander, caseRef: null, caseDate: null, url: null }] }] } as unknown as ReviewDetail} />);
    // 비방 건: 기만 장 사례는 숨기고 비방 장만 남긴다
    expect(screen.queryByText("5. 소비자를 기만하는 광고")).not.toBeInTheDocument();
    expect(screen.getByText("6. 다른 업체나 다른 업체의 제품을 비방하는 표시 또는 광고")).toBeInTheDocument();
    // 맞는 장이 하나도 없으면 칸 제목 아래 안내만 남는다
    view.rerender(<ReviewEvidencePanel detail={{ findings: [{ ...base, violationCode: "6",
      referenceCases: [{ title: "사례집", summary: deceive, caseRef: null, caseDate: null, url: null }] }] } as unknown as ReviewDetail} />);
    expect(screen.getByText("같은 위반 유형의 사례가 없습니다.")).toBeInTheDocument();
    // 세부 항목이 있는 코드(5-다)는 앞 번호로 맞춘다: 기만 장은 그대로
    view.rerender(<ReviewEvidencePanel detail={{ findings: [{ ...base, violationCode: "5-다",
      referenceCases: [{ title: "사례집", summary: deceive, caseRef: null, caseDate: null, url: null }] }] } as unknown as ReviewDetail} />);
    expect(screen.getByText("5. 소비자를 기만하는 광고")).toBeInTheDocument();
  });
  it("writes the evidence as a short list with the location from its hierarchy", () => {
    const node = { documentId: "d", parentId: null, article: null, paragraph: null, item: null, subitem: null, sourcePage: null, sourceSpan: null, documentVersion: null };
    const finding = { id: "s4", severity: "violation-suspected", phrase: "광고", reason: "근거", allowedCopy: null, alternatives: [],
      evidence: [{ label: "시행령", source: "별표 1 / 원본 줄 18-19", href: null, lawText: "다. 질병 예방 내용의 표 시ㆍ광고", effectiveDate: "2025-09-19",
        hierarchy: { documentId: "d", targetChunkId: "r", complete: true, issues: [], edges: [], nodes: [
          { ...node, id: "d", nodeType: "DOCUMENT", label: "시행령" }, { ...node, id: "b", nodeType: "APPENDIX", label: "별표 1" },
          { ...node, id: "r", nodeType: "APPENDIX", label: "별표 1 / 원본 줄 18-19" }] } }] } satisfies CheckFinding;
    render(<ReviewEvidencePanel detail={{ findings: [finding] } as unknown as ReviewDetail} />);
    expect(screen.getByText("위치").parentElement).toHaveTextContent(/^위치별표 1$/); // 원본 줄 번호는 보여 주지 않는다 (12/29)
    expect(screen.getByText("내용").parentElement).toHaveTextContent("다. 질병 예방 내용의 표시ㆍ광고");
    expect(screen.getByText("시행").parentElement).toHaveTextContent("2025-09-19");
    expect(screen.queryByText("소속")).not.toBeInTheDocument();
  });
  it("shows only an 원문 보기 (쪽) link for OCR-broken cases, without #page", () => {
    const broken = "사례\n녹차추출분말은체지방\n감소\n혈중\nI어희을\n'몽국\n칼슘은\n체중조절이나\n당뇨\nIo옮o\n효과\n초유는\n면역항체기";
    const url = "https://www.mfds.go.kr/brd/m_1060/view.do?seq=14998";
    const finding = { id: "s1", severity: "violation-suspected", phrase: "광고", reason: "근거", allowedCopy: null, alternatives: [], evidence: [],
      referenceCases: [{ title: "사례집", summary: broken, caseRef: "fc1959b68d6d1e90:PG045:S0114", caseDate: null, url }] } satisfies CheckFinding;
    const view = render(<ReviewEvidencePanel detail={{ findings: [finding] } as unknown as ReviewDetail} />);
    expect(screen.getByRole("link", { name: "원문 보기 (45쪽)" })).toHaveAttribute("href", url);
    expect(screen.queryByText(/녹차추출분말|이미지로 된 쪽/)).not.toBeInTheDocument();
    view.rerender(<ReviewEvidencePanel detail={{ findings: [{ ...finding, referenceCases: [{ ...finding.referenceCases[0], url: null }] }] } as unknown as ReviewDetail} />);
    expect(screen.getByText("이미지로 된 쪽이라 원문 PDF 45쪽에서 확인해 주세요.")).toBeInTheDocument();
  });
});
