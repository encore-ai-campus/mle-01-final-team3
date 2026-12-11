import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { CandidateAudit } from "../../api/reviewFlowTypes";
import { RejectedCandidates } from "./RejectedCandidates";

const audit: CandidateAudit = {
  rejectedCandidates: [{ chunkId:"law:expired",target:"LEGAL_PROVISION",stage:"GRAPH_EXPANSION",
    reasonCode:"DATE_POLICY_EXCLUDED",source:"graph",requestId:"req",rank:null,score:null,
    scoreType:"NOT_SCORED",originChunkId:"law:origin",returned:false }],
  totalRejected:1,truncated:false,reasonCounts:{ DATE_POLICY_EXCLUDED:1 },coverage:"RETRIEVED_AND_GRAPH_CANDIDATES",
};

describe("rejected candidates", () => {
  it("shows stage, reason, IDs and unscored values without inventing a zero", () => {
    const view = render(<RejectedCandidates audit={audit} />);
    expect(screen.getByText("law:expired")).toBeInTheDocument();
    expect(screen.getByText(/GRAPH_EXPANSION/)).toBeInTheDocument();
    expect(screen.getByText("DATE_POLICY_EXCLUDED")).toBeInTheDocument();
    expect(screen.getAllByText("미산출")).toHaveLength(2);
    view.rerender(<RejectedCandidates />);
    expect(screen.queryByText(/탈락 후보 기록/)).not.toBeInTheDocument();
  });

  it("indicates truncation and recovery by another route", () => {
    render(<RejectedCandidates audit={{ ...audit,totalRejected:4,truncated:true,
      rejectedCandidates:[{ ...audit.rejectedCandidates[0],returned:true }] }} />);
    expect(screen.getByText("전체 4건 중 1건을 표시합니다.")).toBeInTheDocument();
    expect(screen.getByText("예")).toBeInTheDocument();
  });
});
