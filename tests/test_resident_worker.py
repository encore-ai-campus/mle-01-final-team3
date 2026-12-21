"""계속 떠 있는 심의 프로세스(queue_worker --resident, review_worker --serve)."""
import io
import json
import os
import sys
import types

import pytest

from src.supervisor import queue_worker, review_worker
from src.supervisor.checkpoints import KeptCheckpointer
from src.supervisor.queue_worker import ResidentWorker

CHILD = """
import json, os, sys
for line in sys.stdin:
    run_id = json.loads(line)
    if run_id == "die": os._exit(7)
    print("안내 문구")
    print("@@review-worker " + json.dumps([run_id, 1 if run_id == "bad" else 0]), flush=True)
    if run_id == "die-later": os._exit(0)
"""


def test_failure_injection_requires_isolated_queue(monkeypatch):
    monkeypatch.setenv("AGENT_TEST_FAIL_RUN_ID", "run_test_1")
    with pytest.raises(RuntimeError, match="agent_test_queue"):
        review_worker._test_failure_run_id(types.SimpleNamespace(queue_schema="public"))
    assert review_worker._test_failure_run_id(types.SimpleNamespace(queue_schema="agent_test_queue")) == "run_test_1"
    monkeypatch.delenv("AGENT_TEST_FAIL_RUN_ID")
    assert review_worker._test_failure_run_id(types.SimpleNamespace(queue_schema="public")) == ""


@pytest.fixture
def resident(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8")
    env_file = tmp_path / ".env"
    env_file.write_text("A=1")
    worker = ResidentWorker([sys.executable, "-c", CHILD], env_file)
    yield worker
    worker.close()


def test_same_process_handles_jobs_and_returns_exit_codes(resident):
    assert resident("a") == 0
    pid = resident._process.pid
    assert resident("bad") == 1
    assert resident("b") == 0
    assert resident._process.pid == pid


def test_restarts_after_env_change_or_idle_death(resident):
    resident("a")
    pid = resident._process.pid
    stamp = resident.env_file.stat().st_mtime_ns + 1_000_000_000
    os.utime(resident.env_file, ns=(stamp, stamp))
    assert resident("b") == 0
    assert resident._process.pid != pid
    assert resident("die-later") == 0
    resident._process.wait(timeout=5)
    assert resident("c") == 0


def test_death_during_job_is_reported_as_failure(resident):
    assert resident("die") == 7
    assert resident._process is None


def test_serve_prepares_once_and_keeps_going_after_error(monkeypatch, capsys):
    assert queue_worker.REPLY == review_worker.REPLY
    calls = {"store": 0, "prewarm": 0, "guard_prewarm": 0, "jobs": [], "guards": set()}

    def store(url):
        calls["store"] += 1
        return types.SimpleNamespace(elapsed_seconds=lambda run_id: 1.0)

    def process(parser, args, token, store, timer, checkpointer, job_guard):
        calls["jobs"].append((args.run_id, timer.worker_mode))
        calls["guards"].add(id(job_guard))  # 입력 보안 분류기는 프로세스당 하나를 다시 쓴다
        print("안내 문구")
        if args.run_id == "boom":
            raise ValueError("x")
        return 0

    monkeypatch.setenv("AGENT_TOKEN", "t")
    monkeypatch.setenv("AGENT_DATABASE_URL", "postgresql://unused/agent")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(review_worker, "ReviewJobStore", store)
    monkeypatch.setattr(review_worker, "_prewarm", lambda *a: calls.__setitem__("prewarm", calls["prewarm"] + 1))
    monkeypatch.setattr(review_worker, "_prewarm_guard", lambda guard: calls.__setitem__("guard_prewarm", calls["guard_prewarm"] + 1))
    monkeypatch.setattr(review_worker, "_process", process)
    monkeypatch.setattr(sys, "argv", ["review_worker", "--serve", "--env-file", "none.env"])
    monkeypatch.setattr(sys, "stdin", io.StringIO('"a"\n"boom"\n"b"\n'))
    assert review_worker.main() == 0
    assert len(calls.pop("guards")) == 1
    assert calls == {"store": 1, "prewarm": 1, "guard_prewarm": 1, "jobs": [(r, "worker:resident") for r in ("a", "boom", "b")]}
    replies = [json.loads(line[len(review_worker.REPLY):]) for line in capsys.readouterr().out.splitlines()]
    assert replies == [["a", 0], ["boom", 1], ["b", 0]]


def test_kept_checkpointer_reuses_and_reopens():
    opened, closed, alive = [], [], [True]

    class Context:
        def __enter__(self):
            def execute(_sql):
                if not alive[0]:
                    raise OSError("끊김")
            opened.append(types.SimpleNamespace(conn=types.SimpleNamespace(execute=execute)))
            return opened[-1]

        def __exit__(self, *exc):
            closed.append(1)

    kept = KeptCheckpointer("url", opener=lambda url: Context())
    assert kept() is kept()
    alive[0] = False
    assert kept() is opened[1]
    kept.close()
    assert len(opened) == len(closed) == 2


@pytest.mark.parametrize("flags, resident", [([], True), (["--no-resident"], False), (["--once"], False)])
def test_resident_is_default(monkeypatch, flags, resident):
    started, ran = [], []

    class Fake:
        def __init__(self, command, env_file):
            assert "--serve" in command

        def start(self):
            started.append(1)

        def __call__(self, run_id):
            return 0

        def close(self):
            started.append("closed")

    def handle(store, run):
        ran.append(isinstance(run, Fake))
        raise KeyboardInterrupt

    monkeypatch.delenv("AGENT_CHECKPOINT", raising=False)
    monkeypatch.setattr(queue_worker, "load_dotenv", lambda *a: None)
    monkeypatch.setattr(queue_worker, "job_database_url", lambda: "unused")
    monkeypatch.setattr(queue_worker, "ReviewJobStore", lambda url: None)
    monkeypatch.setattr(queue_worker, "ResidentWorker", Fake)
    monkeypatch.setattr(queue_worker, "process_next", handle)
    monkeypatch.setattr(sys, "argv", ["queue_worker", *flags])
    assert queue_worker.main() == 0
    assert ran == [resident]
    assert started == ([1, "closed"] if resident else [])
