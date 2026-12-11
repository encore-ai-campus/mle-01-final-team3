"""팀 Aura 재적재 속도 측정: 같은 입력을 배치 크기만 바꿔 4번 MERGE 재적재한다.

서비스가 쉬는 시간에만 실행한다. 이미 적재된 범위를 같은 키로 다시 쓰므로 노드·관계 수는 변하지 않아야 한다.
매 실행 뒤 스냅샷을 찍어 실행 전 스냅샷과 비교한다.
  .venv/Scripts/python.exe docs/evidence/aura_load_perf_2026-12-11/run_aura_perf.py [배치 크기 ...]
실행 전부터 있던 무결성 문제는 known_before_run에 적고, 적재로 새로 생긴 문제만 실패로 본다.
"""

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts.graph_load_snapshot import collect_snapshot, compare_snapshots  # noqa: E402
from src.graph_loading.extraction_loader import connect  # noqa: E402

OUT = Path(__file__).resolve().parent
DATABASE = "9ce17d97"
INPUTS = ["data/data_extraction/core_20261204/legal.jsonl", "data/data_extraction/core_20261204/structured.jsonl",
          "data/data_extraction/core_20261204/llm.jsonl", "data/data_evaluation/load_runs/retry_20261203.jsonl"]
POLICY = "data/data_evaluation/load_runs/accepted_core_scope_rejects_20261204.json"
BATCH_SIZES = (250, 500, 1000, 2000)
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")


def snapshot(name: str) -> dict:
    driver, _ = connect("aura")
    try:
        with driver.session(database=DATABASE) as s:
            data = {"target": "aura", "database": DATABASE, **collect_snapshot(s)}
    finally:
        driver.close()
    (OUT / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


def main() -> int:
    before = json.loads((OUT / "before.json").read_text(encoding="utf-8"))
    # 실행 전부터 있던 문제(전후 값이 같음)는 이번 적재 탓이 아니므로 따로 적고, 새 문제만 실패로 본다.
    known = set(compare_snapshots(before, before))
    log_path = OUT / "run_log.json"
    log = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else {"runs": [], "problems": {}}
    log["known_before_run"] = sorted(known)
    runs, problems = log["runs"], log["problems"]
    sizes = [int(a) for a in sys.argv[1:]] or BATCH_SIZES
    for size in sizes:
        cmd = [PY, "-m", "src.graph_loading.extraction_loader", "--input", *INPUTS, "--target", "aura",
               "--confirm-aura", "--database", DATABASE, "--evidence", "text", "--batch-size", str(size),
               "--reject-policy", POLICY, "--rejects", f"output/extraction_core/aura_perf_b{size}_rejects_20261211.jsonl"]
        t0 = time.time()
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        wall = round(time.time() - t0, 1)
        result = json.loads(p.stdout[p.stdout.index("{"):]) if "{" in p.stdout else {}
        run = {"batch_size": size, "exit_code": p.returncode, "wall_seconds": wall,
               "load_seconds": result.get("seconds"), "records": result.get("records"),
               "rows_per_second": round(result["records"] / result["seconds"], 1) if result.get("seconds") else None,
               "invalid_records": result.get("invalid_records"), "write_failed_rows": result.get("write_failed_rows"),
               "db_unmatched_rows": result.get("db_unmatched_rows"), "reject_policy": result.get("reject_policy")}
        if p.returncode:
            run["stderr_tail"] = p.stderr[-2000:]
        runs.append(run)
        print(json.dumps(run, ensure_ascii=False), flush=True)
        after = snapshot(f"after_b{size}")
        problems[f"before_vs_after_b{size}"] = [x for x in compare_snapshots(before, after) if x not in known]
        if p.returncode or problems[f"before_vs_after_b{size}"]:
            break  # 이상이 있으면 더 쓰지 않는다
    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(problems, ensure_ascii=False, indent=2))
    return 1 if any(problems.values()) or any(r["exit_code"] for r in runs) else 0


if __name__ == "__main__":
    raise SystemExit(main())
