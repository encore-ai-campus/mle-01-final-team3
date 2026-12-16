"""검색 평가 결과 폴더에서 R-Precision을 계산한다. 검색을 다시 돌리지 않는다.

R-Precision: 사례의 정답 근거 수가 R개일 때, 상위 R개 중 정답 비율.
정답이 1개면 1위만, 2개면 상위 2개만 본다. 최대값이 항상 1이라 정답 수가 적어도 상한이 낮아지지 않는다.

입력: score_search_eval_100 결과 폴더의 case_scores.jsonl(대상·정답 청크) + search_results.jsonl(순위)
순위: 대상별 순서(주 지표). 전: RRF 결합 대상 범위 상위 10, 후: 운영 응답 중 대상 종류 결과.
정답: strict(정답 청크 ID 일치만).

  uv run python -m scripts.r_precision_search_eval data/data_evaluation/search_baseline/eval_v3_107_20261216
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path


def r_precision(ranking: list[str], gold: set[str]) -> float:
    r = len(gold)
    return sum(cid in gold for cid in ranking[:r]) / r if r else 0.0


def group_of(row: dict) -> str:
    return "광고 문구" if row["caseId"].startswith("AG") else row["queryType"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_dir", type=Path)
    args = parser.parse_args(argv)

    rows = {r["caseId"]: r for r in map(json.loads, (args.run_dir / "case_scores.jsonl").open(encoding="utf-8"))}
    per_case = []
    for rec in map(json.loads, (args.run_dir / "search_results.jsonl").open(encoding="utf-8")):
        row = rows[rec["sampleId"]]
        gold = set(row["goldChunkIds"])
        target = row["target"]
        after = [r["chunkId"] for r in rec["response"]["results"] if not target or r["evidenceType"] == target]
        before = rec["before"]["targetChunkIds"]
        per_case.append({"caseId": row["caseId"], "group": group_of(row), "R": len(gold),
                         "before": r_precision(before, gold), "after": r_precision(after, gold)})

    groups = defaultdict(list)
    for c in per_case:
        groups["전체"].append(c)
        groups[c["group"]].append(c)
    summary = {}
    for name, cs in groups.items():
        n = len(cs)
        summary[name] = {"n": n, "before": round(sum(c["before"] for c in cs) / n, 4),
                         "after": round(sum(c["after"] for c in cs) / n, 4)}
        print(f"{name:10} n={n:3}  R-Precision {summary[name]['before']:.3f} -> {summary[name]['after']:.3f}")

    out = args.run_dir / "r_precision.json"
    out.write_text(json.dumps({"metric": "R-Precision (strict, 대상별 순서)", "summary": summary,
                               "cases": per_case}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
