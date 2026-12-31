"""접수된 Agent 작업을 순서대로 실행하는 상주 워커.

검색기와 모델 설정을 점검한 뒤 별도 프로세스로 실행한다. 각 작업은 기존
review_worker가 처리하며 완료 통지 재전송도 같은 경로를 쓴다.
review_worker 하나를 계속 켜 두고 작업을 넘긴다 (검색 모델을 한 번만 불러온다).
--no-resident나 --once를 주면 작업마다 새로 띄운다.
AGENT_CHECKPOINT=on이면 쉬는 동안 하루 한 번 보관 기간(7일)이 지난 체크포인트를 지운다.
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from dotenv import load_dotenv

from . import worker_ready
from .review_jobs import ReviewJobStore, job_database_url


ROOT = Path(__file__).resolve().parents[2]
REPLY = "@@review-worker "  # review_worker.REPLY와 같다 (무거운 모듈이라 불러오지 않고, 같은지 테스트로 확인한다)
logger = logging.getLogger(__name__)


class ActionableStore(Protocol):
    def next_actionable_run_id(self) -> str | None: ...


def process_next(store: ActionableStore, run: Callable[[str], int]) -> bool:
    """작업이 있으면 한 건을 실행하고, 실패 시 반복 처리하지 않도록 중단한다."""
    run_id = store.next_actionable_run_id()
    if run_id is None:
        return False
    if run(run_id) != 0:
        raise RuntimeError(f"Agent 작업 처리 실패 runId={run_id}; 원인을 해결한 뒤 워커를 다시 실행하세요.")
    return True


class ResidentWorker:
    """review_worker --serve 하나를 켜 두고 runId를 넘겨 처리한다. 돌려주는 값은 작업마다 띄울 때의 종료 코드와 같다.

    별도 프로세스라 심의 중 죽어도 큐 워커는 살아 있다. 쉬는 사이 죽었거나 .env가 바뀌었으면 다음 작업 전에 새로 띄운다.
    """

    env: dict[str, str] | None = None  # 심의 프로세스에 넘길 환경. None이면 이 프로세스의 환경을 그대로 물려준다

    def __init__(self, command: list[str], env_file: Path):
        self.command, self.env_file = command, env_file
        self._process: subprocess.Popen | None = None
        self._env_stamp: int | None = None

    def _stamp(self) -> int | None:
        return self.env_file.stat().st_mtime_ns if self.env_file.exists() else None

    def start(self) -> None:
        self._env_stamp = self._stamp()
        self._process = subprocess.Popen(self.command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         text=True, encoding="utf-8", errors="replace", env=self.env)

    def __call__(self, run_id: str) -> int:
        if self._process is not None:
            if self._process.poll() is not None:
                logger.warning("심의 프로세스가 꺼져 있어 다시 띄웁니다 code=%s", self._process.returncode)
                self.close()
            elif self._stamp() != self._env_stamp:
                logger.info(".env가 바뀌어 심의 프로세스를 다시 띄웁니다")
                self.close()
        if self._process is None:
            self.start()
        process = self._process
        try:
            process.stdin.write(json.dumps(run_id) + "\n")
            process.stdin.flush()
        except OSError:  # 준비하다 죽었다. 아래에서 종료 코드를 돌려준다
            pass
        for line in process.stdout:
            if line.startswith(REPLY):
                replied, code = json.loads(line[len(REPLY):])
                if replied == run_id:
                    return code
            else:
                print(line, end="")
        self.close()
        return process.returncode or 1

    def close(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        try:
            process.stdin.close()  # 입력이 닫히면 스스로 끝난다
        except OSError:
            pass
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        process.stdout.close()


def daily_cleanup(store):
    """AGENT_CHECKPOINT=on이면 하루 한 번 체크포인트를 지우는 정리기를 만든다. 꺼져 있으면 None."""
    if os.environ.get("AGENT_CHECKPOINT", "off").strip().lower() != "on":
        return None
    from .checkpoints import DailyCleanup  # 정리기는 체크포인터를 켰을 때만 불러온다

    return DailyCleanup(store, job_database_url())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--search", choices=("live", "fixed"), default="live")
    parser.add_argument("--index-version")
    parser.add_argument("--retriever", choices=("fused", "neo4j_fused"))
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--poll-seconds", type=float, default=2)
    parser.add_argument("--once", action="store_true", help="대기 작업 한 건만 처리하고 종료")
    parser.add_argument("--resident", action=argparse.BooleanOptionalAction, default=True,
                        help="검색기를 한 번만 준비해 계속 쓴다 (기본. 메모리 약 1.6GB 유지, 코드·색인을 바꾸면 다시 켜야 한다). "
                             "--no-resident: 작업마다 새로 준비한다 (느리지만 쉴 때 메모리를 쓰지 않는다)")
    args = parser.parse_args()
    if args.poll_seconds <= 0:
        parser.error("--poll-seconds는 0보다 커야 합니다.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    worker_ready.clear()  # 이전 실행의 상태로 준비됨이 보이지 않게 한다
    # 심의 프로세스에는 .env를 읽기 전의 환경을 넘긴다. 여기서 읽은 값을 물려주면 .env를 바꿔도 옛 값이 앞선다
    process_env = dict(os.environ)
    load_dotenv(args.env_file)
    store = ReviewJobStore(job_database_url())
    tidy = daily_cleanup(store)

    def command(target: str) -> list[str]:
        command = [sys.executable, "-m", "src.supervisor.review_worker", target,
                   "--env-file", str(args.env_file), "--search", args.search]
        if args.index_version:
            command.extend(("--index-version", args.index_version))
        if args.retriever:
            command.extend(("--retriever", args.retriever))
        if args.snapshot:
            command.extend(("--snapshot", str(args.snapshot)))
        return command

    def run(run_id: str) -> int:
        return subprocess.run(command(run_id), cwd=ROOT, check=False, env=process_env).returncode

    resident = ResidentWorker(command("--serve"), args.env_file) if args.resident and not args.once else None
    if resident is not None:
        resident.env = process_env
        resident.start()  # 첫 작업이 오기 전에 준비를 시작한다
        run = resident

    try:
        while True:
            handled = process_next(store, run)
            if args.once:
                return 0
            if not handled:
                if tidy is not None:
                    tidy()  # 쉬는 틈에 하루 한 번 오래된 체크포인트를 지운다
                time.sleep(args.poll_seconds)
    except KeyboardInterrupt:
        return 0
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        if resident is not None:
            resident.close()


if __name__ == "__main__":
    raise SystemExit(main())
