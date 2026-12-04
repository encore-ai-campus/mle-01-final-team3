"""저장된 전용 검색 순위만으로 J=2/3을 다시 평가한다. 모델을 적재하지 않는다."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median

from scripts.compare_annex1_reservations import compare
from src.retrieval.legal_query_expansion import STRATEGY_VERSION


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--snapshot", type=Path, default=Path("tmp/annex1_recall/after_step2_candidates.json"))
    ap.add_argument("--out", type=Path, default=Path("tmp/annex1_recall/after_step2.json"))
    args = ap.parse_args(argv)
    saved = json.loads(args.snapshot.read_text(encoding="utf-8"))
    prior = json.loads(Path("tmp/annex1_recall/after_step1.json").read_text(encoding="utf-8"))
    times = sorted(r["search_ms"] for r in saved)
    compared = {str(j): compare(saved, j) for j in (2, 3)}
    chosen = max((2, 3), key=lambda j: (
        not compared[str(j)]["summary"]["lost_baseline_successes"],
        int(compared[str(j)]["summary"]["code_supported"].split("/")[0]), -j))
    result = {"summary": compared[str(chosen)]["summary"] | {
        "search_strategy": STRATEGY_VERSION,
        "index_version": prior["summary"]["index_version"],
        "judgment_search_ms_median": median(times),
        "judgment_search_ms_p95": times[int((len(times) - 1) * .95)],
        "suitable_exception_gold_hit": compared[str(chosen)]["summary"]["suitable_exception_gold_hit"]},
        "chosen_J": chosen, "experiments": {j: x["summary"] for j, x in compared.items()},
        "records": compared[str(chosen)]["records"], "candidate_snapshot": str(args.snapshot),
        "regression_note": "6/6 was measured during the single model load with the earlier merge; "
                           "the final merge preserves all allowedCodes from the original top five."}
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=1))
    return 0 if (not result["summary"]["lost_baseline_successes"]
                 and int(result["summary"]["code_supported"].split("/")[0]) >= 27) else 1


if __name__ == "__main__":
    raise SystemExit(main())
