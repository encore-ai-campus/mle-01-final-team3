"""계속 떠 있는 심의 프로세스(queue_worker --resident, review_worker --serve)."""
import io
import json
import os
import sys
import types
from pathlib import Path

import pytest

from src.supervisor import queue_worker, review_worker
from src.supervisor.checkpoints import KeptCheckpointer
from src.supervisor.queue_worker import ResidentWorker
from src.supervisor import worker_ready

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


@pytest.mark.parametrize(("process_value", "expected"), [(None, 0.009), ("0.25", 0.25)])
def test_review_worker_uses_process_env_before_env_file(monkeypatch, tmp_path, process_value, expected):
    """직접 실행과 상주(--serve) 모두 이 main()을 지난다: 프로세스 환경변수 → .env → 기본값."""
    from src.guardrail import security_model

    env_file = tmp_path / ".env"
    env_file.write_text("AGENT_INPUT_GUARD_THRESHOLD=0.009\nAGENT_TOKEN=file\nAGENT_DATABASE_URL=postgresql://unused/x\n")
    environ = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_")}
    if process_value:
        environ["AGENT_INPUT_GUARD_THRESHOLD"] = process_value
    monkeypatch.setattr(os, "environ", environ)
    monkeypatch.setattr(security_model, "THRESHOLD", security_model.THRESHOLD)
    seen = {}

    def serve(parser, args, token):
        seen.update(token=token, threshold=security_model.THRESHOLD)
        return 0

    monkeypatch.setattr(review_worker, "_serve", serve)
    monkeypatch.setattr(sys, "argv", ["review_worker", "--serve", "--env-file", str(env_file)])
    assert review_worker.main() == 0
    assert seen == {"token": "file", "threshold": expected}


@pytest.mark.parametrize("flags", [[], ["--once"]])
def test_queue_worker_does_not_hand_env_file_values_to_the_review_process(monkeypatch, tmp_path, flags):
    env_file = tmp_path / ".env"
    env_file.write_text("CP3461_FROM_FILE=1\n")
    environ = dict(os.environ, CP3461_FROM_PROCESS="2")
    monkeypatch.setattr(os, "environ", environ)
    passed = []

    class Fake:
        env = None

        def __init__(self, command, env_file):
            pass

        def start(self):
            passed.append(self.env)

        def __call__(self, run_id):
            return 0

        def close(self):
            pass

    def handle(store, run):
        if flags:
            run("run_x")
        raise KeyboardInterrupt

    monkeypatch.delenv("AGENT_CHECKPOINT", raising=False)
    monkeypatch.setattr(queue_worker, "job_database_url", lambda: "unused")
    monkeypatch.setattr(queue_worker, "ReviewJobStore", lambda url: None)
    monkeypatch.setattr(queue_worker, "ResidentWorker", Fake)
    monkeypatch.setattr(queue_worker, "process_next", handle)
    monkeypatch.setattr(queue_worker.subprocess, "run",
                        lambda command, **kwargs: passed.append(kwargs["env"]) or types.SimpleNamespace(returncode=0))
    monkeypatch.setattr(sys, "argv", ["queue_worker", "--env-file", str(env_file), *flags])
    assert queue_worker.main() == 0
    assert environ["CP3461_FROM_FILE"] == "1"  # 큐 워커 자신은 .env를 읽는다
    assert passed[0]["CP3461_FROM_PROCESS"] == "2" and "CP3461_FROM_FILE" not in passed[0]


# ---------- CP35-3: 프로세스가 떠 있는 것과 작업을 받을 준비는 다르다 ----------


@pytest.fixture
def status(monkeypatch, tmp_path):
    from src.guardrail import security_model

    monkeypatch.setattr(worker_ready, "STATUS_PATH", tmp_path / "status.json")
    monkeypatch.setattr(worker_ready, "PROC", tmp_path / "no-proc")
    monkeypatch.setattr(security_model, "THRESHOLD", 0.5)
    monkeypatch.setenv("AGENT_INPUT_GUARD", "model")
    monkeypatch.setenv("AGENT_INPUT_GUARD_MODEL_DIR", str(tmp_path / "model"))
    return tmp_path


class Failing:
    mode = "model"

    def __init__(self, error=OSError("없음")):
        self.model, self.error = self, error

    def score(self, text):
        if self.error:
            raise self.error


@pytest.mark.parametrize(("files", "reason"), [
    (None, "MODEL_DIR_NOT_FOUND"),
    ((), "MODEL_FILE_MISSING"),
    (("model.onnx",), "TOKENIZER_MISSING"),
    (("model.onnx", "tokenizer.json"), "INIT_FAILED:OSError"),
])
def test_not_ready_reason_names_what_is_missing(status, files, reason):
    if files is not None:
        (status / "model").mkdir()
        for name in files:
            (status / "model" / name).write_bytes(b"x")
    assert worker_ready.report(Failing()) is False
    assert worker_ready.read() == (False, reason)
    assert worker_ready.main() == 1


def test_broken_model_files_fail_readiness_with_the_real_loader(status):
    from src.guardrail.job_guard import JobGuard

    (status / "model").mkdir()
    for name in ("model.onnx", "tokenizer.json"):
        (status / "model" / name).write_bytes(b"broken")
    ready, reason = worker_ready.check_guard(JobGuard(mode="model"))
    assert not ready and reason.startswith("INIT_FAILED:")


def test_ready_only_when_the_configured_guard_works(status, monkeypatch):
    from src.guardrail import security_model

    assert worker_ready.read() == (False, "STARTING")  # 아직 아무것도 쓰지 않았다
    assert worker_ready.report(Failing(error=None)) is True
    assert worker_ready.read() == (True, "READY") and worker_ready.main() == 0
    monkeypatch.setattr(security_model, "THRESHOLD", None)
    assert worker_ready.check_guard(Failing(error=None)) == (False, "INVALID_THRESHOLD")
    monkeypatch.setenv("AGENT_INPUT_GUARD", "modle")
    assert worker_ready.check_guard(None) == (False, "INVALID_MODE")
    monkeypatch.setenv("AGENT_INPUT_GUARD", "off")
    assert worker_ready.check_guard(None) == (True, "READY")


def test_dead_serve_process_is_not_ready(status, monkeypatch):
    worker_ready.write(True, "READY")
    proc = status / "proc"
    (proc / str(os.getpid())).mkdir(parents=True)
    monkeypatch.setattr(worker_ready, "PROC", proc)
    stat = proc / str(os.getpid()) / "stat"
    stat.write_text("1 (python) S 0", encoding="utf-8")
    assert worker_ready.read() == (True, "READY")
    stat.write_text("1 (python) Z 0", encoding="utf-8")
    assert worker_ready.read() == (False, "SERVE_PROCESS_GONE")
    stat.unlink()
    assert worker_ready.read() == (False, "SERVE_PROCESS_GONE")


def test_serve_reports_not_ready_keeps_the_job_contract_and_recovers(status, monkeypatch, capsys):
    guard, seen = Failing(), []

    def process(parser, args, token, store, timer, checkpointer, job_guard):
        seen.append((worker_ready.read(), job_guard is guard))
        if args.run_id == "b":
            guard.error = None  # 모델 파일을 채웠다
        return 0

    monkeypatch.setenv("AGENT_TOKEN", "t")
    monkeypatch.setenv("AGENT_DATABASE_URL", "postgresql://unused/agent")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(review_worker, "ReviewJobStore", lambda url: types.SimpleNamespace(elapsed_seconds=lambda r: 1.0))
    monkeypatch.setattr(review_worker, "_prewarm", lambda *a: None)
    monkeypatch.setattr(review_worker, "_job_guard", lambda: guard)
    monkeypatch.setattr(review_worker, "_prewarm_guard", lambda g: None)
    monkeypatch.setattr(review_worker, "_process", process)
    monkeypatch.setattr(sys, "argv", ["review_worker", "--serve", "--env-file", "none.env"])
    monkeypatch.setattr(sys, "stdin", io.StringIO('"a"\n"b"\n"c"\n'))
    assert review_worker.main() == 0
    # 준비되지 않아도 작업은 받아 같은 가드로 처리한다(GUARDRAIL_ERROR 계약). 상태만 실패였다가 회복된다
    assert [s[0][0] for s in seen] == [False, False, True] and all(s[1] for s in seen)


def test_queue_worker_drops_the_previous_status(status, monkeypatch):
    worker_ready.write(True, "READY")
    monkeypatch.delenv("AGENT_CHECKPOINT", raising=False)
    monkeypatch.setattr(queue_worker, "load_dotenv", lambda *a: None)
    monkeypatch.setattr(queue_worker, "job_database_url", lambda: "unused")

    def unavailable(url):
        raise OSError("DB")

    monkeypatch.setattr(queue_worker, "ReviewJobStore", unavailable)
    monkeypatch.setattr(sys, "argv", ["queue_worker"])
    with pytest.raises(OSError):
        queue_worker.main()
    assert worker_ready.read() == (False, "STARTING")


def test_compose_worker_healthcheck_uses_the_readiness_command():
    text = Path("docker/compose.yaml").read_text(encoding="utf-8")
    assert '"python", "-m", "src.supervisor.worker_ready"' in text.split("\n  worker:")[1]
