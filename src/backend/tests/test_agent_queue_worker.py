"""Agent 접수 큐를 사람이 runId를 입력하지 않고 처리하는 경로."""

import psycopg2
import pytest

from src.supervisor.queue_worker import process_next
from src.supervisor.review_jobs import ReviewJobStore


def test_next_actionable_run_prefers_queued_and_retries_undelivered_result(agent_db):
    store = ReviewJobStore(agent_db)
    with psycopg2.connect(store.dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO review_jobs (run_id, review_id, stage, status, payload) VALUES "
            "(%s, %s, %s, %s, %s), (%s, %s, %s, %s, %s)",
            ("first", "review-a", "AI_SCREENING", "QUEUED", "{}",
             "second", "review-b", "AI_SCREENING", "SUCCEEDED", "{}"),
        )
    assert store.next_actionable_run_id() == "first"
    with psycopg2.connect(store.dsn) as conn, conn.cursor() as cur:
        cur.execute("UPDATE review_jobs SET status = 'SUCCEEDED', payload = NULL WHERE run_id = %s", ("first",))
    assert store.next_actionable_run_id() == "second"


def test_process_next_stops_on_worker_error():
    class Store:
        def next_actionable_run_id(self):
            return "run-1"

    seen = []
    assert process_next(Store(), lambda run_id: seen.append(run_id) or 0)
    assert seen == ["run-1"]
    with pytest.raises(RuntimeError, match="run-1"):
        process_next(Store(), lambda _run_id: 1)
