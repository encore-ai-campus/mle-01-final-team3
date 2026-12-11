import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { EvidenceHierarchy, EvidencePath } from "../../api/reviewFlowTypes";
import { EvidenceHierarchyPanel } from "./EvidenceHierarchyPanel";
import { EvidencePaths } from "./EvidencePaths";

const hierarchy: EvidenceHierarchy = {
  documentId: "doc", targetChunkId: "p", complete: true, issues: [],
  nodes: [
    { id: "doc", nodeType: "DOCUMENT", label: "식품법", documentId: "doc", parentId: null, article: null,
      paragraph: null, item: null, subitem: null, sourcePage: null, sourceSpan: null, documentVersion: "v1" },
    { id: "p", nodeType: "PARAGRAPH", label: "제8조 제1항", documentId: "doc", parentId: "doc", article: 8,
      paragraph: 1, item: null, subitem: null, sourcePage: 2, sourceSpan: "제8조 제1항", documentVersion: "v1" },
  ],
  edges: [{ fromId: "p", toId: "doc", type: "BELONGS_TO_DOCUMENT", direction: "OUTGOING", basis: "CHUNK_METADATA" }],
};

describe("hierarchy and observed paths", () => {
  it("keeps ownership separate from observed traversal and shows endpoints", () => {
    const path: EvidencePath = { originChunkId: "p", targetChunkId: "q", steps: [
      { kind: "CHUNK", id: "p", label: "제8조 제1항" },
      { kind: "RELATION", id: "DEFINED_BY", label: "정의", fromId: "3", toId: "p", direction: "INCOMING" },
      { kind: "VIOLATION_TYPE", id: "3", code: "3", ruleVersion: "v1", label: "위반 유형 3 · 기능성 오인" },
      { kind: "RELATION", id: "DEFINED_BY", label: "정의", fromId: "3", toId: "q", direction: "OUTGOING" },
      { kind: "CHUNK", id: "q", label: "별표" },
    ] };
    render(<><EvidenceHierarchyPanel hierarchy={hierarchy} /><EvidencePaths paths={[path]} /></>);
    const ownership = screen.getByRole("region", { name: "법령 소속 계층" });
    expect(ownership).toHaveTextContent("상위 노드: doc");
    expect(ownership).not.toHaveTextContent("DEFINED_BY");
    expect(screen.getByRole("region", { name: "실제 탐색 경로" })).toHaveTextContent("기능성 오인");
    expect(screen.getByText("3 → p")).toBeInTheDocument();
    expect(screen.getByText("탐색 방향: 역방향")).toBeInTheDocument();
    expect(screen.getByText("코드: 3 · 기준 버전: v1")).toBeInTheDocument();
  });

  it("marks missing ancestors and keeps old reports readable", () => {
    const view = render(<EvidenceHierarchyPanel hierarchy={{ ...hierarchy, complete: false, issues: ["MISSING_PARENT:a"] }} />);
    expect(screen.getByText("일부 상위 노드를 확인하지 못했습니다.")).toBeInTheDocument();
    view.rerender(<EvidenceHierarchyPanel />);
    expect(screen.queryByRole("region", { name: "법령 소속 계층" })).not.toBeInTheDocument();
  });
});
