"""저장된 최초 검색 응답으로 기존 흐름(evaluate_with_search)과 그래프 흐름(evaluate_with_graph)을 비교한다.

판정 모델은 부르지 않는다. 대신 정해진 규칙으로 답하는 판정 함수를 두 흐름에 똑같이 넣고,
(1) 판정 함수가 받은 근거, (2) 완료 통지 본문, (3) 진행 기록 순서가 표본마다 같은지 본다.
규칙 판정: 허용 코드가 있는 첫 법령 근거가 있으면 그 코드로 부적합, 없으면 적합(코드 없음).

    uv run python -m scripts.compare_review_graph
    uv run python -m scripts.compare_review_graph --output docs/experiments/review_graph_equivalence.json
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

from src.model.build_finetune_data import make_job
from src.retrieval.search_snapshot import ReplaySearch, read_jsonl
from src.supervisor.experiment_options import R3bSupplement
from src.supervisor.fixed_review import Prediction
from src.supervisor.retrieval_evidence import evaluate_with_search
from src.supervisor.review_graph import evaluate_with_graph

ROOT = Path(__file__).resolve().parents[1]
VAL64 = ROOT / "data/data_evaluation/cot_react/judge_cp07_val64"
SEARCH126 = ROOT / "data/data_evaluation/search_baseline/cp07_search126"
# (이름, 입력 파일, 최초 검색 저장본, 보완 검색 저장본 또는 None)
DATASETS = [
    ("val64_v8", VAL64 / "inputs/judge_search_input.jsonl", VAL64 / "initial_search", None),
    ("val64_v8_r3b", VAL64 / "inputs/judge_search_input.jsonl", VAL64 / "initial_search",
     VAL64 / "diagnostics/retry_probe_annex_items.jsonl"),
    *[(f"val64_{v}", VAL64 / "inputs/judge_search_input.jsonl", VAL64 / f"initial_search_guarded_{v}", None)
      for v in ("v9", "v10", "v12", "v13")],
    ("search126_v8", SEARCH126 / "inputs/search_input.jsonl", SEARCH126 / "initial_search", None),
    *[(f"search126_{v}", SEARCH126 / "inputs/search_input.jsonl", SEARCH126 / f"initial_search_guarded_{v}", None)
      for v in ("v9", "v10", "v16", "v17")],
]


def rule_judge(seen: list):
    def judge(job, search):
        seen.append(search.model_dump(mode="json", by_alias=True))
        law = next((item for item in search.results
                    if item.evidence_type == "LEGAL_PROVISION" and item.citation and item.allowed_codes), None)
        if law is None:
            return Prediction(sentenceId="s1", decision="SUITABLE", violationCode=None, rationale="규칙 판정",
                              evidenceIds=[], caseIds=[])
        return Prediction(sentenceId="s1", decision="UNSUITABLE", violationCode=law.allowed_codes[0],
                          rationale="규칙 판정", evidenceIds=[law.result_id], caseIds=[])
    return judge


class Recorder:
    """ProgressSink처럼 호출과 emit을 모두 받아 단계 이름과 상태만 적는다."""

    def __init__(self):
        self.steps: list[tuple[str, str]] = []

    def __call__(self, event):
        self.steps.append((event["step"], event.get("status", "DONE")))

    def emit(self, step, status="DONE", **_):
        self.steps.append((step, status))


def run(flow, job, as_of, initial: list[dict], retry: list[dict] | None):
    search = ReplaySearch(initial)
    replay_retry = ReplaySearch(retry) if retry is not None else None
    supplement = R3bSupplement(lambda query, heads: replay_retry(query)) if replay_retry else None
    seen, recorder = [], Recorder()
    completion = flow(job, lambda request, on_progress=None: search(request), rule_judge(seen), as_of,
                      supplement=supplement, on_progress=recorder)
    misses = search.misses + (replay_retry.misses if replay_retry else [])
    traces = supplement.traces if supplement else []
    return {"completion": completion, "judgeInput": seen, "steps": recorder.steps, "misses": misses,
            "supplementOutcome": [t["outcome"] for t in traces]}


def compare_dataset(name: str, inputs: Path, snapshot_dir: Path, retry_path: Path | None) -> dict:
    rows = {row["id"]: row for row in map(json.loads, inputs.read_text(encoding="utf-8").splitlines())}
    initial = read_jsonl(snapshot_dir / "initial_search.jsonl", "initial_search")
    retry = read_jsonl(retry_path, "retry_search_probe") if retry_path else None
    summary = {"dataset": name, "samples": 0, "same": 0, "diff": [], "misses": [], "status": Counter(),
               "supplement": Counter()}
    for record in initial:
        row = rows[record["sampleId"]]
        job, as_of = make_job(row), date.fromisoformat(row["asOfDate"])
        old = run(evaluate_with_search, job, as_of, initial, retry)
        new = run(evaluate_with_graph, job, as_of, initial, retry)
        summary["samples"] += 1
        if old["misses"] or new["misses"]:
            summary["misses"].append(row["id"])
            continue
        fields = [key for key in ("completion", "judgeInput", "steps", "supplementOutcome") if old[key] != new[key]]
        if fields:
            summary["diff"].append({"id": row["id"], "fields": fields})
        else:
            summary["same"] += 1
        completion = old["completion"]
        summary["status"][completion.get("report", {}).get("decision") or completion["error"]["code"]] += 1
        summary["supplement"].update(old["supplementOutcome"])
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, help="결과 JSON을 저장할 경로 (없으면 화면에만 출력)")
    args = parser.parse_args()

    results = []
    for name, inputs, snapshot_dir, retry_path in DATASETS:
        if not (snapshot_dir / "initial_search.jsonl").is_file():
            print(f"{name}: 저장본 없음, 건너뜀")
            continue
        result = compare_dataset(name, inputs, snapshot_dir, retry_path)
        results.append(result)
        extra = f" 보완={dict(result['supplement'])}" if result["supplement"] else ""
        print(f"{name}: 표본 {result['samples']}, 같음 {result['same']}, 다름 {len(result['diff'])}, "
              f"재생 실패 {len(result['misses'])} | 결과 {dict(result['status'])}{extra}")
        for item in result["diff"][:5]:
            print(f"  다름 {item['id']}: {item['fields']}")

    total = sum(r["samples"] for r in results)
    same = sum(r["same"] for r in results)
    diff = sum(len(r["diff"]) for r in results)
    misses = sum(len(r["misses"]) for r in results)
    print(f"합계: 표본 {total}, 같음 {same}, 다름 {diff}, 재생 실패 {misses}")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2, default=dict) + "\n", encoding="utf-8")
    return 0 if diff == 0 and misses == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
