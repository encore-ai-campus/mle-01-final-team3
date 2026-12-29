import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { CandidateAudit } from "../../api/reviewFlowTypes";
import { RejectedCandidates } from "./RejectedCandidates";
import { ChunkNamesContext } from "./chunkNamesContext";
import { chunkNames } from "../../api/runEvents";

const audit: CandidateAudit = {
  rejectedCandidates: [{ chunkId:"law:expired",target:"LEGAL_PROVISION",stage:"GRAPH_EXPANSION",
    reasonCode:"DATE_POLICY_EXCLUDED",source:"graph",requestId:"req",rank:null,score:null,
    scoreType:"NOT_SCORED",originChunkId:"law:origin",returned:false }],
  totalRejected:1,truncated:false,reasonCounts:{ DATE_POLICY_EXCLUDED:1 },coverage:"RETRIEVED_AND_GRAPH_CANDIDATES",
};

describe("rejected candidates", () => {
  it("shows rank and candidate only, without IDs, codes or reasons", () => {
    const view = render(<RejectedCandidates audit={audit} />);
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["순위", "후보"]);
    expect(screen.queryByText(/law:expired|DATE_POLICY_EXCLUDED|GRAPH_EXPANSION|기준일|단계/)).not.toBeInTheDocument();
    view.rerender(<RejectedCandidates />);
    expect(screen.queryByText(/탈락 후보/)).not.toBeInTheDocument();
  });

  it("keeps only the top 3 by rank without totals or reason counts", () => {
    const many = Array.from({ length: 15 }, (_, index) => ({ ...audit.rejectedCandidates[0], chunkId: `c${index}`, rank: 15 - index, returned: index === 14 }));
    render(<RejectedCandidates audit={{ ...audit, totalRejected: 248, rejectedCandidates: many, reasonCounts: { DATE_POLICY_EXCLUDED: 248 } }} />);
    expect(screen.getByText("탈락 후보", { selector: "summary" })).toBeInTheDocument();
    expect(screen.queryByText(/248건|상위 \d+건/)).not.toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "사유별 건수" })).not.toBeInTheDocument();
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("1");
    // 순위 칸의 🔗 아이콘에 마우스를 올리면 설명 (후보 이름 옆엔 글이 없다)
    const mark = within(rows[0]).getByRole("img", { name: "연결 조항으로 최종 근거에 들어감" });
    expect(mark.closest("td")).toBe(rows[0].querySelector("td"));
    expect(mark).toHaveAttribute("data-tip", "검색 순위에선 빠졌지만 연결 조항으로 최종 근거에 들어감");
    expect(within(rows[1]).queryByRole("img")).not.toBeInTheDocument();
    expect(screen.queryByText(/제외되었습니다/)).not.toBeInTheDocument();
  });
  it("names candidates from the run trace and falls back to the article number", () => {
    const known = chunkNames([{ seq: 1, step: "LEGAL_TRACE", kind: "DROPPED", status: "DONE", occurredAt: "", data: {
      node: { chunkId: "kfs:PG203:S1", label: "page 203, lines 19-21", title: "건강기능식품의 기준 및 규격" }, reason: "NOT_RETAINED" } },
      { seq: 2, step: "LEGAL_TRACE", kind: "SELECTED", status: "DONE", occurredAt: "", data: { node: { chunkId: "law:B001:R004", label: "별표 1 / 원본 줄 17-17", title: "시행령" } } }]);
    const row = (chunkId: string, rank: number) => ({ ...audit.rejectedCandidates[0], chunkId, rank });
    // 법무 화면: 쪽 번호까지
    const view = render(<ChunkNamesContext.Provider value={{ ...known, showPages: true }}><RejectedCandidates audit={{ ...audit, totalRejected: 4,
      rejectedCandidates: [row("kfs:PG203:S1", 1), row("kfs:PG203:S1", 5), row("law:B001:R002", 2), row("other:A034:P002", 3)] }} /></ChunkNamesContext.Provider>);
    const cells = screen.getAllByRole("row").slice(1).map((r) => r.textContent);
    expect(cells).toHaveLength(3);
    expect(cells[0]).toContain("「건강기능식품의 기준 및 규격」 203쪽");
    expect(cells[1]).toContain("「시행령」 별표 1");
    expect(cells[2]).toContain("제34조 제2항");
    view.unmount();
    // 마케팅 화면: 쪽 단위 자료는 문서 이름만
    render(<ChunkNamesContext.Provider value={known}><RejectedCandidates audit={{ ...audit, totalRejected: 1, rejectedCandidates: [row("kfs:PG203:S1", 1)] }} /></ChunkNamesContext.Provider>);
    expect(screen.getAllByRole("row")[1].textContent).toContain("「건강기능식품의 기준 및 규격」");
    expect(screen.getAllByRole("row")[1].textContent).not.toContain("203쪽");
  });
  it("uses the title and label recorded in the audit when the run trace has no name", () => {
    const row = { ...audit.rejectedCandidates[0], chunkId: "fffc:PG033:S0033", stage: "NARROWING" as const, rank: 1,
      title: "식품 등의 부당한 표시 또는 광고의 내용 기준 해설서", label: "page 33" };
    render(<ChunkNamesContext.Provider value={{ ...chunkNames([]), showPages: true }}><RejectedCandidates audit={{ ...audit, rejectedCandidates: [row] }} /></ChunkNamesContext.Provider>);
    const cell = screen.getAllByRole("row")[1].textContent ?? "";
    expect(cell).toContain("「식품 등의 부당한 표시 또는 광고의 내용 기준 해설서」");
    expect(cell).toContain("33쪽");
  });

  it("puts out-of-scope (LEGAL_GUARD) candidates after the others and marks them", () => {
    const row = (chunkId: string, rank: number, stage: CandidateAudit["rejectedCandidates"][number]["stage"]) =>
      ({ ...audit.rejectedCandidates[0], chunkId, rank, stage, title: `문서 ${chunkId}`, label: "제1조" });
    render(<RejectedCandidates audit={{ ...audit, totalRejected: 4, rejectedCandidates: [
      row("g1", 1, "LEGAL_GUARD"), row("g2", 2, "LEGAL_GUARD"), row("n1", 5, "NARROWING"), row("n2", 7, "FINAL_SELECTION")] }} />);
    const rows = screen.getAllByRole("row").slice(1).map((r) => r.textContent ?? "");
    expect(rows).toHaveLength(3);
    expect(rows[0]).toContain("문서 n1");
    expect(rows[1]).toContain("문서 n2");
    expect(rows[2]).toContain("문서 g1");
    expect(rows[2]).toContain("적용 대상 아님");
    expect(rows[0]).not.toContain("적용 대상 아님");
  });

  it("shows the same document name once when pages are hidden and fills the gap with the next candidate", () => {
    const title = "건강기능식품의 기준 및 규격";
    const page = (n: number, rank: number) => ({ ...audit.rejectedCandidates[0], chunkId: `hff:PG0${n}:S00${n}`, stage: "NARROWING" as const, rank, title, label: `page ${n}` });
    const other = { ...audit.rejectedCandidates[0], chunkId: "case:1", target: "REFERENCE_CASE" as const, stage: "NARROWING" as const, rank: 1, title: "아연 사례", label: "page 1" };
    const last = { ...audit.rejectedCandidates[0], chunkId: "law:A008", stage: "NARROWING" as const, rank: 4 };
    render(<RejectedCandidates audit={{ ...audit, rejectedCandidates: [other, page(33, 2), page(34, 3), last] }} />);
    const rows = screen.getAllByRole("row").slice(1).map((row) => row.textContent ?? "");
    expect(rows).toHaveLength(3);
    expect(rows.filter((row) => row.includes(`「${title}」`))).toHaveLength(1);
    expect(rows[2]).toContain("4");
  });

  it("hides case numbers of the case collection when pages are hidden", () => {
    const rec = (n: number, rank: number) => ({ ...audit.rejectedCandidates[0], chunkId: `rec:R${n}`, target: "REFERENCE_CASE" as const, stage: "NARROWING" as const, rank, title: "식품관련법 위반사례", label: `record ${n}` });
    render(<RejectedCandidates audit={{ ...audit, rejectedCandidates: [rec(639, 1), rec(4318, 2)] }} />);
    const rows = screen.getAllByRole("row").slice(1).map((row) => row.textContent ?? "");
    expect(rows).toHaveLength(1);
    expect(rows[0]).toContain("「식품관련법 위반사례」");
    expect(rows[0]).not.toMatch(/번 사례/);
  });
});
