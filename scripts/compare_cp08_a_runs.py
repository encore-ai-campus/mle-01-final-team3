"""CP08 조건 A 실행 결과(scored_predictions.jsonl) 여러 개를 표본별로 비교한다.

    uv run python -m scripts.compare_cp08_a_runs \
        --inputs data/data_evaluation/cot_react/judge_cp07_val64/inputs/judge_search_input.jsonl \
        --run v8ctl=<결과폴더>/A/scored_predictions.jsonl --run v12=<결과폴더>/A/scored_predictions.jsonl \
        --pair v8ctl:v12 --out compare.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

GROUPS = {"all": None, "approved_baseline": "approved_baseline", "ai_verified": "ai_verified"}


def _decision(row: dict) -> tuple[str | None, str | None, list[str]]:
    pred = row.get("prediction") or {}
    return pred.get("decision"), pred.get("violationCode"), list(pred.get("evidenceIds") or [])


def _correct(row: dict) -> bool:
    return _decision(row)[0] == row["gold"]["decision"]


def counts(rows: list[dict], sets: list[str], group: str | None) -> dict:
    c = {"rows": 0, "correct": 0, "unsuitable": 0, "unsuitableCaught": 0, "codeCorrect": 0,
         "suitable": 0, "suitableFalsePositive": 0, "rejected": 0}
    for row, cp07_set in zip(rows, sets):
        if group and cp07_set != group:
            continue
        gold, (decision, code, _) = row["gold"], _decision(row)
        c["rows"] += 1
        c["correct"] += decision == gold["decision"]
        c["rejected"] += not row.get("prediction")
        if gold["decision"] == "UNSUITABLE":
            c["unsuitable"] += 1
            c["unsuitableCaught"] += decision == "UNSUITABLE"
            c["codeCorrect"] += decision == "UNSUITABLE" and code == gold["violationCode"]
        else:
            c["suitable"] += 1
            c["suitableFalsePositive"] += decision == "UNSUITABLE"
    return c


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--run", action="append", required=True, help="이름=scored_predictions.jsonl")
    parser.add_argument("--pair", action="append", default=[], help="기준:비교 (표본별 개선·악화)")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    inputs = [json.loads(line) for line in args.inputs.open(encoding="utf-8")]
    ids, sets = [row["id"] for row in inputs], [row["cp07Set"] for row in inputs]
    runs = {}
    for spec in args.run:
        name, path = spec.split("=", 1)
        runs[name] = [json.loads(line) for line in Path(path).open(encoding="utf-8")]
        if len(runs[name]) != len(ids):
            raise ValueError(f"{name}: 행 수 {len(runs[name])} != {len(ids)}")

    report = {"metrics": {name: {g: counts(rows, sets, sel) for g, sel in GROUPS.items()} for name, rows in runs.items()},
              "pairs": {}}
    for spec in args.pair:
        a, b = spec.split(":")
        changed = []
        for i, sample_id in enumerate(ids):
            ra, rb = runs[a][i], runs[b][i]
            if _decision(ra)[:2] != _decision(rb)[:2]:
                changed.append({"id": sample_id, "set": sets[i], "text": inputs[i]["text"],
                                "gold": [ra["gold"]["decision"], ra["gold"]["violationCode"]],
                                a: list(_decision(ra)[:2]), b: list(_decision(rb)[:2])})
        report["pairs"][spec] = {
            "sameDecision": sum(_decision(x)[0] == _decision(y)[0] for x, y in zip(runs[a], runs[b])),
            "sameDecisionCodeEvidence": sum(_decision(x) == _decision(y) for x, y in zip(runs[a], runs[b])),
            "improved": [ids[i] for i in range(len(ids)) if not _correct(runs[a][i]) and _correct(runs[b][i])],
            "worsened": [ids[i] for i in range(len(ids)) if _correct(runs[a][i]) and not _correct(runs[b][i])],
            "changedDecisionOrCode": changed,
        }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
