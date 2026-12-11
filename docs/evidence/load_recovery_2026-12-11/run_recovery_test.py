"""적재 중 강제 종료 → 재실행 복구 시험 (로컬 전용).

1) recoveryclean: 한 번에 끝까지 적재 → 기준 스냅샷
2) recoverycrash: 노드 단계에서 강제 종료 → 관계 단계에서 강제 종료 → 끝까지 재실행 → 한 번 더 재실행
   각 단계 뒤 스냅샷을 찍고, 최종 결과를 기준 스냅샷과 비교한다.

두 DB 모두 미리 비워 두고 위반 유형 시드를 넣어야 한다. 실행:
  .venv/Scripts/python.exe docs/evidence/load_recovery_2026-12-11/run_recovery_test.py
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
INPUTS = [f"output/extraction_core/{n}.jsonl" for n in ("legal", "structured", "llm")]
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")


def loader_cmd(database: str, tag: str) -> list[str]:
    return [PY, "-m", "src.graph_loading.extraction_loader", "--input", *INPUTS,
            "--target", "local", "--database", database, "--evidence", "text",
            "--rejects", f"output/extraction_core/recovery_{tag}_rejects_20261211.jsonl"]


def counts(driver, database: str) -> tuple[int, int]:
    with driver.session(database=database) as s:
        n = s.run("MATCH (x) RETURN count(x) AS c").single()["c"]
        r = s.run("MATCH ()-[x]->() RETURN count(x) AS c").single()["c"]
    return n, r


def snapshot(driver, database: str, name: str) -> dict:
    with driver.session(database=database) as s:
        data = {"target": "local", "database": database, **collect_snapshot(s)}
    (OUT / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


def run_full(database: str, tag: str) -> dict:
    t0 = time.time()
    p = subprocess.run(loader_cmd(database, tag), cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    result = json.loads(p.stdout[p.stdout.index("{"):]) if "{" in p.stdout else {}
    run = {"step": tag, "exit_code": p.returncode, "wall_seconds": round(time.time() - t0, 1), "result": result}
    if p.returncode:
        run["stderr_tail"] = p.stderr[-2000:]
    return run


def run_and_kill(driver, database: str, tag: str, phase: str) -> dict:
    """phase='node': 노드가 늘기 시작하고 관계가 아직 0일 때, 'rel': 관계가 늘기 시작하면 강제 종료."""
    base_n, base_r = counts(driver, database)
    t0 = time.time()
    p = subprocess.Popen(loader_cmd(database, tag), cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    killed_at = None
    while p.poll() is None:
        n, r = counts(driver, database)
        if phase == "node" and n >= base_n + 5000 and r == base_r:
            killed_at = (n, r)
        elif phase == "rel" and r >= base_r + 3000:
            killed_at = (n, r)
        if killed_at:
            p.kill()  # Windows: TerminateProcess, 정상 종료 처리 없이 즉시 끝냄
            p.wait()
            break
        time.sleep(0.2)
    return {"step": tag, "phase": phase, "killed": killed_at is not None,
            "exit_code": p.returncode, "seconds_before_kill": round(time.time() - t0, 1),
            "counts_when_kill_decided": killed_at, "counts_before_run": [base_n, base_r]}


def main() -> int:
    driver, _ = connect("local")
    log = []
    try:
        log.append(run_full("recoveryclean", "clean"))
        clean = snapshot(driver, "recoveryclean", "clean_full")

        log.append(run_and_kill(driver, "recoverycrash", "crash1_node", "node"))
        snapshot(driver, "recoverycrash", "crash_after_kill1_node_phase")
        log.append(run_and_kill(driver, "recoverycrash", "crash2_rel", "rel"))
        snapshot(driver, "recoverycrash", "crash_after_kill2_rel_phase")
        log.append(run_full("recoverycrash", "resume"))
        resumed = snapshot(driver, "recoverycrash", "crash_after_rerun")
        log.append(run_full("recoverycrash", "repeat"))
        repeated = snapshot(driver, "recoverycrash", "crash_after_second_rerun")
    finally:
        driver.close()

    def same_db(snap: dict) -> dict:
        return {**snap, "database": "compare"}

    verdict = {
        "clean_vs_resumed": compare_snapshots(same_db(clean), same_db(resumed)),
        "resumed_vs_repeated": compare_snapshots(same_db(resumed), same_db(repeated)),
    }
    (OUT / "run_log.json").write_text(json.dumps({"runs": log, "problems": verdict}, ensure_ascii=False, indent=2) + "\n",
                                      encoding="utf-8")
    print(json.dumps({"runs": log, "problems": verdict}, ensure_ascii=False, indent=2))
    return 1 if any(verdict.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
