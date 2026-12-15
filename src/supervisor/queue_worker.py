"""접수된 Agent 작업을 순서대로 실행하는 상주 워커.

검색기와 모델 설정을 점검한 뒤 별도 프로세스로 실행한다. 각 작업은 기존
review_worker가 처리하며 완료 통지 재전송도 같은 경로를 쓴다.
AGENT_CHECKPOINT=on이면 쉬는 동안 하루 한 번 보관 기간(7일)이 지난 체크포인트를 지운다.
"""

import argparse
import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from dotenv import load_dotenv

from .review_jobs import ReviewJobStore, job_database_url


ROOT = Path(__file__).resolve().parents[2]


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
    args = parser.parse_args()
    if args.poll_seconds <= 0:
        parser.error("--poll-seconds는 0보다 커야 합니다.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    load_dotenv(args.env_file)
    store = ReviewJobStore(job_database_url())
    tidy = daily_cleanup(store)

    def run(run_id: str) -> int:
        command = [sys.executable, "-m", "src.supervisor.review_worker", run_id,
                   "--env-file", str(args.env_file), "--search", args.search]
        if args.index_version:
            command.extend(("--index-version", args.index_version))
        if args.retriever:
            command.extend(("--retriever", args.retriever))
        if args.snapshot:
            command.extend(("--snapshot", str(args.snapshot)))
        return subprocess.run(command, cwd=ROOT, check=False).returncode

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


if __name__ == "__main__":
    raise SystemExit(main())
