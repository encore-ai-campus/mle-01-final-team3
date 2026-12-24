"""심의 그래프 체크포인터(LangGraph PostgresSaver)를 Agent DB에 연결하고, 오래된 기록을 지운다.

팀 합의 (2026-12-15)
- 위치: Agent DB(AGENT_DATABASE_URL)의 전용 스키마 agent_checkpoint
- 표: 프로그램이 처음 연결할 때 스키마와 표를 직접 만든다 (PostgresSaver.setup, 버전이 오르면 표 구조도 맞춘다)
- 보관: 심의 완료 후 7일. 큐 워커가 쉬는 동안 하루 한 번 스스로 지운다 (DailyCleanup, AGENT_CHECKPOINT=on일 때).
  따로 예약 작업을 등록하지 않는다. 직접 지우려면 `python -m src.supervisor.checkpoints --days 7`
- thread_id(체크포인트를 묶는 번호)는 runId

psycopg 3을 쓴다(기존 작업표는 psycopg2). 주소는 바꾸지 않고, SQLAlchemy 형식(postgresql+psycopg2://)이면 코드에서 맞춘다.
psycopg·langgraph-checkpoint-postgres는 체크포인터를 켤 때만 불러온다.
"""

import argparse
import logging
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from langgraph.checkpoint.postgres import PostgresSaver

logger = logging.getLogger(__name__)

SCHEMA = "agent_checkpoint"
RETENTION_DAYS = 7
CLEANUP_EVERY = 24 * 60 * 60   # 하루 한 번
CLEANUP_RETRY = 60 * 60        # 실패하면 한 시간 뒤에 다시
_SETUP_LOCK = "agent.checkpoint.setup"
SETUP_LOCK_POLL = 0.1


def checkpoint_dsn(url: str) -> str:
    """작업표(review_jobs)와 같은 주소를 psycopg 3이 읽는 형식으로."""
    for prefix in ("postgresql+psycopg2://", "postgresql+psycopg://"):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix):]
    return url


@contextmanager
def open_checkpointer(url: str, *, schema: str = SCHEMA) -> Iterator["PostgresSaver"]:  # noqa: F821
    """전용 스키마에 연결한 PostgresSaver. 스키마·표가 없으면 만든다 (여러 워커가 동시에 떠도 한 번만)."""
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg import Connection, sql
    from psycopg.rows import dict_row

    # PostgresSaver가 요구하는 연결 설정: 자동 확정, 준비된 문장 끔, dict 행
    conn = Connection.connect(checkpoint_dsn(url), autocommit=True, prepare_threshold=0, row_factory=dict_row,
                              options=f"-c search_path={schema}")
    try:
        # pg_advisory_lock으로 기다리면 교착이 난다. 표를 만드는 쪽의 CREATE INDEX CONCURRENTLY가
        # 기다리는 연결의 문장이 끝나기를 기다리기 때문이다. 짧은 문장으로 나눠 다시 물어본다
        while not conn.execute(
            "SELECT pg_try_advisory_lock(hashtext(%s)) AS locked", (_SETUP_LOCK,)
        ).fetchone()["locked"]:
            time.sleep(SETUP_LOCK_POLL)
        try:
            conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
            saver = PostgresSaver(conn)
            saver.setup()
        finally:
            conn.execute("SELECT pg_advisory_unlock(hashtext(%s))", (_SETUP_LOCK,))
        yield saver
    finally:
        conn.close()


class KeptCheckpointer:
    """계속 떠 있는 워커용. 연결 하나를 심의마다 다시 쓰고, 끊겼으면 새로 연다."""

    def __init__(self, url: str, opener: Callable = open_checkpointer):
        self.url, self.opener = url, opener
        self._context = self._saver = None

    def __call__(self):
        if self._saver is not None:
            try:
                self._saver.conn.execute("SELECT 1")
                return self._saver
            except Exception:  # noqa: BLE001 - 쉬는 사이 끊긴 연결
                self.close()
        context = self.opener(self.url)
        self._saver = context.__enter__()
        self._context = context
        return self._saver

    def close(self) -> None:
        context, self._context, self._saver = self._context, None, None
        if context is not None:
            context.__exit__(None, None, None)


def delete_runs(saver, run_ids: Iterable[str]) -> int:
    """실행들의 체크포인트를 지운다. 없는 runId는 그냥 넘어간다."""
    count = 0
    for run_id in run_ids:
        saver.delete_thread(run_id)
        count += 1
    return count


def cleanup(store, saver, *, days: int = RETENTION_DAYS, now: datetime | None = None) -> int:
    """완료(또는 멈춘 지) days일이 지난 실행의 체크포인트를 지운다. 작업표 행은 그대로 둔다."""
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    return delete_runs(saver, store.expired_run_ids(cutoff))


class DailyCleanup:
    """큐 워커가 쉬는 틈에 불러 하루 한 번 보관 기간이 지난 체크포인트를 지운다.

    워커가 켜진 뒤 처음 쉬는 틈에 한 번 지우고, 그 뒤로는 하루마다 지운다.
    지우기에 실패해도 예외를 올리지 않는다 (로그만 남기고 한 시간 뒤에 다시 해 본다). 심의는 붙잡지 않는다.
    """

    def __init__(self, store, url: str, *, days: int = RETENTION_DAYS, every: float = CLEANUP_EVERY,
                 retry: float = CLEANUP_RETRY, clock: Callable[[], float] = time.monotonic,
                 opener: Callable = None):
        self.store, self.url, self.days, self.every, self.retry, self.clock = store, url, days, every, retry, clock
        self.opener = opener or open_checkpointer
        self.next_at = clock()

    def __call__(self) -> int | None:
        """지울 때가 되었으면 지우고 지운 실행 수를 돌려준다. 아직 때가 아니거나 실패하면 None."""
        if self.clock() < self.next_at:
            return None
        try:
            with self.opener(self.url) as saver:
                deleted = cleanup(self.store, saver, days=self.days)
        except Exception as exc:  # noqa: BLE001 - DB 끊김·권한 등. 워커는 계속 돈다
            self.next_at = self.clock() + self.retry
            logger.warning("체크포인트 정리 실패, %.0f분 뒤 다시 합니다 error=%s: %s",
                           self.retry / 60, type(exc).__name__, exc)
            return None
        self.next_at = self.clock() + self.every
        logger.info("체크포인트 정리: %d건(실행 단위)을 지웠습니다. 기준 %d일", deleted, self.days)
        return deleted


def main() -> int:
    from dotenv import load_dotenv

    from .review_jobs import ReviewJobStore, job_database_url

    parser = argparse.ArgumentParser(description="보관 기간이 지난 심의 그래프 체크포인트를 지금 바로 지운다 (평소에는 큐 워커가 하루 한 번 지운다).")
    parser.add_argument("--days", type=int, default=RETENTION_DAYS, help=f"보관 일수 (기본 {RETENTION_DAYS})")
    parser.add_argument("--env-file", default=".env")
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days는 1 이상이어야 합니다.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    load_dotenv(args.env_file)
    url = job_database_url()
    with open_checkpointer(url) as saver:
        deleted = cleanup(ReviewJobStore(url), saver, days=args.days)
    print(f"체크포인트 {deleted}건(실행 단위)을 지웠습니다. 기준: {args.days}일")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
