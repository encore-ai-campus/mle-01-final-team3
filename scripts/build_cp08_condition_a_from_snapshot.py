"""CP08 조건 A 입력(eval-retrieved.jsonl)의 근거 목록만 다른 최초 검색 저장본으로 바꿔 다시 만든다.

모델 담당의 CP08 실행 패키지(`cp08_base_abcd_20261207_execfix2_basepatch.zip`)의
`experiment_conditions/eval-retrieved.jsonl`을 기준으로, 행마다 user 메시지의 `evidence`·`productFacts`만
저장본을 재생해 만든 값으로 바꾼다. system 프롬프트, `context`(제품 정보), 정답(completion)은 그대로 둔다.

근거 목록은 운영과 같은 경로(`evaluate_with_search` → `model_messages`)로 만든다. 같은 v8 저장본으로 만들면
기준 파일과 64/64 같아야 한다(`--expect-same`로 확인).

    uv run python -m scripts.build_cp08_condition_a_from_snapshot \
        --snapshot data/data_evaluation/cot_react/judge_cp07_val64/initial_search/initial_search.jsonl \
        --inputs data/data_evaluation/cot_react/judge_cp07_val64/inputs/judge_search_input.jsonl \
        --base <패키지>/experiment_conditions/eval-retrieved.jsonl --expect-same
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from src.model.build_finetune_data import make_job
from src.retrieval.search_snapshot import ReplaySearch
from src.supervisor.fixed_review import model_messages
from src.supervisor.retrieval_evidence import evaluate_with_search


class _Captured(Exception):
    pass


def _request_payload(row: dict, search: ReplaySearch) -> dict:
    """판정 모델에 보낼 user 메시지(JSON)를 만든다. 판정은 하지 않는다."""
    captured: dict = {}

    def judge(job, fixed):
        captured["payload"] = json.loads(model_messages(job.text, job.product_category, fixed)[-1]["content"])
        raise _Captured

    try:
        outcome = evaluate_with_search(make_job(row), search, judge, as_of=date.fromisoformat(row["asOfDate"]))
    except _Captured:
        return captured["payload"]
    raise RuntimeError(f"{row['id']}: 판정 전에 실패 {outcome}")


def rebuild(snapshot: Path, inputs: Path, base: Path) -> tuple[list[dict], int]:
    search = ReplaySearch(json.loads(line) for line in snapshot.open(encoding="utf-8"))
    rows = [json.loads(line) for line in inputs.open(encoding="utf-8")]
    base_rows = [json.loads(line) for line in base.open(encoding="utf-8")]
    if len(rows) != len(base_rows):
        raise ValueError(f"행 수가 다름: inputs {len(rows)}, base {len(base_rows)}")
    out, same = [], 0
    for row, example in zip(rows, base_rows):
        new = _request_payload(row, search)
        user = json.loads(example["prompt"][1]["content"])
        for key in ("text", "productCategory", "asOfDate"):
            if user[key] != new[key]:
                raise ValueError(f"{row['id']}: {key}가 기준 파일과 다름 (입력 순서 확인)")
        same += user["evidence"] == new["evidence"] and user["productFacts"] == new["productFacts"]
        user["evidence"], user["productFacts"] = new["evidence"], new["productFacts"]
        prompt = [example["prompt"][0], {**example["prompt"][1], "content": json.dumps(user, ensure_ascii=False)}]
        out.append({**example, "prompt": prompt})
    if search.misses:
        raise RuntimeError(f"저장본에 없는 요청: {search.misses}")
    return out, same


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--snapshot", type=Path, required=True, help="최초 검색 저장본 initial_search.jsonl")
    parser.add_argument("--inputs", type=Path, required=True, help="judge_search_input.jsonl (기준 파일과 같은 순서)")
    parser.add_argument("--base", type=Path, required=True, help="패키지의 eval-retrieved.jsonl")
    parser.add_argument("--out", type=Path, help="새 eval-retrieved.jsonl. 없으면 비교만 한다")
    parser.add_argument("--expect-same", action="store_true", help="모든 행의 근거가 기준과 같아야 통과")
    args = parser.parse_args(argv)
    rows, same = rebuild(args.snapshot, args.inputs, args.base)
    print(f"rows={len(rows)} evidence_same={same} evidence_changed={len(rows) - same}")
    if args.expect_same and same != len(rows):
        return 1
    if args.out:
        args.out.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
