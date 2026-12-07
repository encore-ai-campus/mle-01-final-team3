"""stage_loss.jsonl 집계: 필수 근거 도달률(1단계)과 근거를 잃은 단계(2단계)를 근거 종류·구간별로 낸다.

  uv run python -m scripts.summarize_search_stage_loss --run-dir data/data_evaluation/search_baseline/cp07_search126 \
      [--exclude-ids-from data/data_evaluation/cot_react/judge_cp07_val64/inputs/judge_search_input.jsonl]

--exclude-ids-from: 그 파일의 표본 ID·그룹(SYN-CP06-Gxx)과 겹치는 행을 'overlapsJudgeVal64'로 표시하고 따로 집계한다.
출력: <run-dir>/stage_loss_summary.json
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

KINDS = {  # 문서 ID 앞부분 → 근거 종류
    ("426e03491e10c123", "B001"): "시행령 별표1",
    ("426e03491e10c123", None): "시행령 조문",
    ("c6e1f86dbab0f4c7", None): "건강기능식품 공전",
}


def kind(evidence_id: str) -> str:
    doc, section = evidence_id.split(":")[1:3]
    return KINDS.get((doc, section)) or KINDS.get((doc, None)) or f"기타({doc[:8]})"


def group(sample_id: str) -> str:
    return "-".join(sample_id.split("-")[:3]) if sample_id.startswith("SYN-") else sample_id


def bucket(rank: int | None, edges=(3, 5, 10, 20, 50, 100)) -> str:
    if rank is None:
        return "없음"
    for edge in edges:
        if rank <= edge:
            return f"≤{edge}"
    return f">{edges[-1]}"


def ratio(n: int, d: int) -> dict:
    return {"num": n, "den": d, "rate": round(n / d, 4) if d else None}


def summarize(rows: list[dict]) -> dict:
    stage_by_kind = defaultdict(Counter)
    judgment_rank = defaultdict(Counter)
    demotion = []
    for r in rows:
        for g in r["required"]:
            k = kind(g["evidenceId"])
            stage_by_kind[k][g["stage"]] += 1
            if g["stage"] == "CUT_AT_SELECTION":
                if g["isJudgmentRow"]:
                    judgment_rank[k][bucket(g["judgmentRank"])] += 1
                else:
                    demotion.append({"id": r["id"], "evidenceId": g["evidenceId"],
                                     "poolRank": g["poolRank"], "orderedRank": g["orderedRank"]})
    found = lambda g: g["stage"] in ("FOUND", "FOUND_BY_GRAPH")
    with_req = [r for r in rows if r["required"]]
    return {
        "rows": len(rows),
        "rowsAllRequiredFound": ratio(sum(all(found(g) for g in r["required"]) for r in with_req), len(with_req)),
        "rowsAnyRequiredFound": ratio(sum(any(found(g) for g in r["required"]) for r in with_req), len(with_req)),
        "requiredEvidence": ratio(sum(found(g) for r in rows for g in r["required"]),
                                  sum(len(r["required"]) for r in rows)),
        "stageByKind": {k: dict(v) for k, v in sorted(stage_by_kind.items())},
        "cutJudgmentRowRankBuckets": {k: dict(v) for k, v in judgment_rank.items()},
        "cutNonJudgmentPoolVsOrdered": demotion,
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--exclude-ids-from", type=Path)
    a = p.parse_args(argv)
    with (a.run_dir / "stage_loss.jsonl").open(encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh]
    if not all(r["stageLossValid"] for r in rows):
        raise SystemExit("감싼 실행의 응답이 스냅샷과 다른 표본이 있습니다 (진단 무효)")
    overlap_ids, overlap_groups = set(), set()
    if a.exclude_ids_from:
        with a.exclude_ids_from.open(encoding="utf-8") as fh:
            for r in map(json.loads, fh):
                overlap_ids.add(r["id"])
                overlap_groups.add(group(r["id"]))
    for r in rows:
        r["overlapsJudgeVal64"] = r["id"] in overlap_ids or group(r["id"]) in overlap_groups
    report = {
        "artifact": "search_stage_loss_summary",
        "note": "정답은 집계에만 사용. AI_VERIFIED 정답은 proxy.",
        "all": summarize(rows),
        "bySplit": {s: summarize([r for r in rows if r["split"] == s]) for s in sorted({r["split"] for r in rows})},
    }
    if a.exclude_ids_from:
        report["independentOfJudgeVal64"] = summarize([r for r in rows if not r["overlapsJudgeVal64"]])
        report["overlapRows"] = sum(r["overlapsJudgeVal64"] for r in rows)
    (a.run_dir / "stage_loss_summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                                       encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
