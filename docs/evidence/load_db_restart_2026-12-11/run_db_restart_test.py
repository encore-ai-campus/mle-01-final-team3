"""적재 중 DB 중단(서버 재시작 상황) 복구 시험 (로컬 전용).

로컬 Neo4j Enterprise의 STOP/START DATABASE로 적재 대상 DB만 내렸다 올린다.
시나리오마다 빈 DB recoverystop을 새로 만들고 위반 유형 시드를 넣은 뒤 시작한다.
  A) 짧은 중단: 노드 단계에서 DB를 내리고 10초 뒤 다시 올린다. 로더는 그동안 계속 실행된다.
     → 같은 명령으로 재실행
  B) 긴 중단: 관계 단계에서 DB를 내리고, 로더가 끝날 때까지 내려 둔 뒤 다시 올린다.
     → 같은 명령으로 재실행 → 한 번 더 재실행
각 재실행 결과를 같은 입력·같은 로더로 빈 DB에 한 번에 적재한 기준 스냅샷
(../load_recovery_2026-12-11/clean_full.json)과 비교한다. 끝나면 recoverystop을 지운다.
  .venv/Scripts/python.exe docs/evidence/load_db_restart_2026-12-11/run_db_restart_test.py
"""

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts.graph_load_snapshot import collect_snapshot, compare_snapshots  # noqa: E402
from src.graph_loading.extraction_loader import connect  # noqa: E402

OUT = Path(__file__).resolve().parent
DB = "recoverystop"
BASELINE = OUT.parent / "load_recovery_2026-12-11" / "clean_full.json"
INPUTS = [f"output/extraction_core/{n}.jsonl" for n in ("legal", "structured", "llm")]
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")


def loader(tag: str) -> subprocess.Popen:
    cmd = [PY, "-m", "src.graph_loading.extraction_loader", "--input", *INPUTS, "--target", "local",
           "--database", DB, "--evidence", "text",
           "--rejects", f"output/extraction_core/dbstop_{tag}_rejects_20261211.jsonl"]
    return subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8")


def fresh_db(driver) -> None:
    admin(driver, f"DROP DATABASE {DB} IF EXISTS WAIT")
    admin(driver, f"CREATE DATABASE {DB} WAIT")
    subprocess.run([PY, "-m", "scripts.load_violation_type_seed_to_neo4j", "--target", "local", "--database", DB],
                   cwd=ROOT, check=True, capture_output=True)


def admin(driver, statement: str) -> None:
    with driver.session(database="system") as s:
        s.run(statement).consume()


def counts(driver):
    try:
        with driver.session(database=DB) as s:
            return (s.run("MATCH (x) RETURN count(x) AS c").single()["c"],
                    s.run("MATCH ()-[x]->() RETURN count(x) AS c").single()["c"])
    except Exception:
        return None


def snapshot(driver, name: str) -> dict:
    with driver.session(database=DB) as s:
        data = {"target": "local", "database": DB, **collect_snapshot(s)}
    (OUT / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


def summarize(tag, p, out, err, t0, extra=None):
    result = json.loads(out[out.index("{"):]) if "{" in out else None
    row = {"step": tag, "exit_code": p.returncode, "wall_seconds": round(time.time() - t0, 1)}
    if result:
        row.update({k: result.get(k) for k in ("records", "invalid_records", "write_failed_rows",
                                               "db_unmatched_rows", "seconds")})
    else:
        row["error_tail"] = err.strip().splitlines()[-1][:300] if err.strip() else None
    row.update(extra or {})
    return row


def run_with_outage(driver, tag: str, phase: str, down_seconds: float | None) -> dict:
    """phase 조건이 되면 DB를 내린다. down_seconds=None이면 로더가 끝난 뒤에 올린다."""
    base = counts(driver)
    t0 = time.time()
    p = loader(tag)
    out_err = {}
    reader = threading.Thread(target=lambda: out_err.update(zip(("out", "err"), p.communicate())))
    reader.start()
    stopped_at = restarted_after = None
    while p.poll() is None and stopped_at is None:
        c = counts(driver)
        if c and ((phase == "node" and c[0] >= base[0] + 5000 and c[1] == base[1])
                  or (phase == "rel" and c[1] >= base[1] + 3000)):
            stopped_at = {"seconds": round(time.time() - t0, 1), "nodes": c[0], "rels": c[1]}
            admin(driver, f"STOP DATABASE {DB} WAIT")
            break
        time.sleep(0.2)
    if stopped_at and down_seconds is not None:
        time.sleep(down_seconds)
        admin(driver, f"START DATABASE {DB} WAIT")
        restarted_after = down_seconds
    reader.join()
    if stopped_at and down_seconds is None:
        admin(driver, f"START DATABASE {DB} WAIT")
    return summarize(tag, p, out_err.get("out", ""), out_err.get("err", ""), t0,
                     {"phase": phase, "db_stopped_at": stopped_at,
                      "restarted_after_seconds": restarted_after if down_seconds is not None else "after loader exit"})


def run_full(driver, tag: str) -> dict:
    t0 = time.time()
    p = loader(tag)
    out, err = p.communicate()
    return summarize(tag, p, out, err, t0)


def main() -> int:
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    driver, _ = connect("local")
    same = lambda s: {**s, "database": "compare"}  # noqa: E731
    log, problems = [], {}
    try:
        fresh_db(driver)
        log.append(run_with_outage(driver, "A_short_outage", "node", 10))
        snapshot(driver, "A1_after_short_outage")
        log.append(run_full(driver, "A2_rerun"))
        a_rerun = snapshot(driver, "A2_after_rerun")
        problems["A_baseline_vs_rerun"] = compare_snapshots(same(baseline), same(a_rerun))

        fresh_db(driver)
        log.append(run_with_outage(driver, "B_long_outage", "rel", None))
        snapshot(driver, "B1_after_long_outage")
        log.append(run_full(driver, "B2_rerun"))
        b_rerun = snapshot(driver, "B2_after_rerun")
        log.append(run_full(driver, "B3_repeat"))
        b_repeat = snapshot(driver, "B3_after_repeat")
        problems["B_baseline_vs_rerun"] = compare_snapshots(same(baseline), same(b_rerun))
        problems["B_rerun_vs_repeat"] = compare_snapshots(same(b_rerun), same(b_repeat))
    finally:
        admin(driver, f"DROP DATABASE {DB} IF EXISTS WAIT")
        driver.close()
    payload = {"baseline": str(BASELINE.relative_to(ROOT)).replace("\\", "/"), "runs": log, "problems": problems}
    (OUT / "run_log.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 1 if any(problems.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
