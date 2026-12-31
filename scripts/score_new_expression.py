"""새 표현 광고 시험을 저장된 검색 결과로 다시 채점한다 (검색·LLM·DB를 쓰지 않는다).

  uv run python -m scripts.score_new_expression data/data_evaluation/search_new_expression_v2.jsonl

정답 파일을 고치면 이 명령만 다시 실행하면 된다. LLM 사용 조건은 문항마다 3회 평균을 낸 뒤 합친다.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean

from scripts.compare_search_methods import (ABLATIONS, NEW_EXPRESSION, REPS, changed_cases, full_metrics, load_texts,
                                            paired_bootstrap, read_rows)

METRICS = ("Hit@1", "Hit@3", "Hit@5", "Hit@10", "MRR", "allRequiredFound")


def main(argv=None) -> int:
    from scripts.run_retrieval_poc import load_cases
    from scripts.score_search_eval_100 import score_ranking
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    args = parser.parse_args(argv)
    cases = load_cases("all", args.path)
    runs = {name: {r["caseId"]: r for r in read_rows(NEW_EXPRESSION / f"ablation_{name}.jsonl")}
            for name in ("newexp", *(f"newexpLlm{rep}" for rep in REPS))}
    texts = load_texts({i for rows in runs.values() for r in rows.values() for c in ABLATIONS for i in r[c]["legal"]})

    def score(run, condition, case):
        ranking = [(i, texts[i]) for i in runs[run][case["case_id"]][condition]["legal"]]
        return full_metrics(score_ranking(case, ranking)["strict"])

    groups = {"noLlm": ["newexp"], "llm": [f"newexpLlm{rep}" for rep in REPS]}
    summary = {"evalSet": args.path.name, "n": len(cases)}
    for group, names in groups.items():
        per = {c: {case["case_id"]: {m: mean(s[m] for s in scored) for m in METRICS}
                   for case in cases for scored in [[score(name, c, case) for name in names]]} for c in ABLATIONS}
        block = summary[group] = {"scores": {}, "comparisons": {}}
        for c, rows in per.items():
            block["scores"][c] = {m: round((mean if m == "MRR" else sum)([r[m] for r in rows.values()]), 4)
                                  for m in METRICS}
        for before in ("vectorOnly", "bm25Only"):
            x, y = ({cid: r["Hit@5"] for cid, r in per[c].items()} for c in (before, "hybrid"))
            block["comparisons"][f"{before}→hybrid Hit@5"] = {
                **changed_cases(x, y), "bootstrap95": paired_bootstrap([y[i] - x[i] for i in x])}
        block["hybridNeverFoundAt5"] = [cid for cid, r in per["hybrid"].items() if r["Hit@5"] == 0]
    out = NEW_EXPRESSION / f"score_{args.path.stem}.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
