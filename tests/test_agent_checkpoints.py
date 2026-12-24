"""심의 그래프 체크포인터: Agent DB 전용 스키마에 저장하고, 재시도가 이어 쓰고, 보관 기간이 지나면 지운다 (PostgreSQL 필요)."""


import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from threading import Barrier

import psycopg2
import pytest

from src.retrieval.evidence_contract import SearchResult
from src.supervisor.checkpoints import SCHEMA, checkpoint_dsn, cleanup, delete_runs, open_checkpointer
from src.supervisor.review_graph import evaluate_with_graph, thread_config
from src.supervisor.review_jobs import ReviewJobStore
from test_agent_retrieval_evidence import ADAPTER_RECORD, law_judge, make_job, unused_judge
from test_agent_review_jobs import agent_test_url  # noqa: F401 - pytest 픽스처


AS_OF = date(2026, 12, 1)


def recorded():
    return SearchResult.model_validate(json.loads(ADAPTER_RECORD.read_text(encoding="utf-8"))["response"])


@pytest.fixture
def agent_db(agent_test_url):  # noqa: F811
    """테스트마다 비운 작업표와 체크포인트 스키마."""
    store = ReviewJobStore(agent_test_url)
    conn = psycopg2.connect(store.dsn)
    with conn, conn.cursor() as cur:
        cur.execute("TRUNCATE review_jobs RESTART IDENTITY")
        cur.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
    conn.close()
    return agent_test_url


def test_dsn_accepts_sqlalchemy_style_url():
    assert checkpoint_dsn("postgresql+psycopg2://a:b@h:5432/d") == "postgresql://a:b@h:5432/d"
    assert checkpoint_dsn("postgresql://a:b@h/d") == "postgresql://a:b@h/d"


def test_checkpointer_creates_its_own_schema_and_saves_under_run_id(agent_db):
    job = make_job()
    with open_checkpointer(agent_db) as saver:
        completion = evaluate_with_graph(job, lambda request: recorded(), law_judge, AS_OF, checkpointer=saver)
        assert completion["runStatus"] == "SUCCEEDED"
        saved = saver.get_tuple(thread_config(job))
        assert saved.checkpoint["channel_values"]["completion"] == completion

    conn = psycopg2.connect(ReviewJobStore(agent_db).dsn)
    with conn, conn.cursor() as cur:
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s", (SCHEMA,))
        tables = {row[0] for row in cur.fetchall()}
        cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' "
                    "AND table_name = 'checkpoints'")
        in_public = cur.fetchone()[0]
    conn.close()
    assert {"checkpoints", "checkpoint_writes", "checkpoint_blobs"} <= tables
    assert in_public == 0  # 기존 표와 섞이지 않는다

    with open_checkpointer(agent_db) as saver:  # 두 번째 연결: 이미 있는 표를 그대로 쓴다
        assert saver.get_tuple(thread_config(job)) is not None

def test_first_open_is_safe_when_many_connections_start_together(agent_db):
    """표가 없는 DB를 여러 워커가 동시에 처음 열어도 교착 없이 모두 열린다 (2026-12-22 발견)."""
    workers = 4
    barrier = Barrier(workers)

    def open_once(_):
        barrier.wait(timeout=30)
        with open_checkpointer(agent_db) as saver:
            return saver.conn.execute("SELECT max(v) AS v FROM checkpoint_migrations").fetchone()["v"]

    with ThreadPoolExecutor(max_workers=workers) as pool:
        versions = list(pool.map(open_once, range(workers)))
    assert len(set(versions)) == 1 and versions[0] is not None

    conn = psycopg2.connect(ReviewJobStore(agent_db).dsn)
    with conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = %s AND NOT i.indisvalid", (SCHEMA,))
        invalid = cur.fetchone()[0]
    conn.close()
    assert invalid == 0  # 교착으로 만들다 만 색인이 남지 않는다

def test_retry_reuses_saved_search_across_connections(agent_db):
    first, retry = make_job(), make_job(runId="run_ret_002")
    with open_checkpointer(agent_db) as saver:
        evaluate_with_graph(first, lambda request: recorded(), law_judge, AS_OF, checkpointer=saver)
    with open_checkpointer(agent_db) as saver:  # 재시도는 다른 워커 프로세스에서 돈다
        completion = evaluate_with_graph(retry, lambda request: pytest.fail("검색하면 안 됩니다."), law_judge, AS_OF,
                                         checkpointer=saver, previous_run_id=first.run_id,
                                         active_index_version=recorded().indexVersion)
    assert completion["runStatus"] == "SUCCEEDED"


def test_isolated_agent_worker_reuses_search_after_model_failure(agent_db, caplog):
    import logging
    from uuid import uuid4
    from fastapi.testclient import TestClient
    from psycopg2 import sql
    from src.supervisor.fixed_review import ModelUnavailable
    from src.supervisor.main import create_app
    from src.supervisor.review_worker import run_one

    schema = "test_queue_" + uuid4().hex
    conn = psycopg2.connect(ReviewJobStore(agent_db).dsn)
    with conn, conn.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    conn.close()
    isolated = ReviewJobStore(agent_db, queue_schema=schema)
    production = ReviewJobStore(agent_db, queue_schema="public")
    sent = []
    first, retry = make_job(), make_job(runId="run_ret_002")
    client = TestClient(create_app(isolated, "token"))
    headers = {"Authorization": "Bearer token"}

    def fail_judge(job, evidence):
        raise ModelUnavailable

    def search_today(request):
        # 워커는 오늘을 심의 기준일로 요청한다. 실제 검색기처럼 요청한 기준일을 그대로 돌려준다.
        return recorded().model_copy(update={"asOfDate": request["asOfDate"]})

    assert client.post("/internal/v1/review-jobs", headers=headers,
                       json=first.model_dump(mode="json", by_alias=True)).status_code == 202
    assert production.next_actionable_run_id() is None
    with open_checkpointer(agent_db) as saver:
        assert run_one(isolated, first.run_id, None, fail_judge, lambda rid, value: sent.append(value),
                       search=search_today, use_graph=True, checkpointer=saver,
                       active_index_version=recorded().indexVersion)
        assert sent[-1]["error"]["code"] == "MODEL_FAILED"
        assert client.post("/internal/v1/review-jobs", headers=headers,
                           json=retry.model_dump(mode="json", by_alias=True)).status_code == 202
        with caplog.at_level(logging.INFO, logger="src.supervisor.review_graph"):
            assert run_one(isolated, retry.run_id, None, law_judge, lambda rid, value: sent.append(value),
                           search=lambda request: pytest.fail("재시도에서 검색하면 안 됩니다"),
                           use_graph=True, checkpointer=saver, active_index_version=recorded().indexVersion)
    assert sent[-1]["runStatus"] == "SUCCEEDED"
    assert "runId=run_ret_002 이전 runId=run_ret_001" in caplog.text
    assert production.next_actionable_run_id() is None


def test_cleanup_deletes_only_expired_runs(agent_db):
    store = ReviewJobStore(agent_db)
    old, fresh = make_job(runId="run_old"), make_job(runId="run_fresh")
    for job in (old, fresh):
        store.accept(job)
        assert store.claim_review(job.run_id) is not None
    with open_checkpointer(agent_db) as saver:
        for job in (old, fresh):
            evaluate_with_graph(job, lambda request: recorded(), law_judge, AS_OF, checkpointer=saver)
            store.mark_completed(job.run_id, "SUCCEEDED", None)

        conn = psycopg2.connect(store.dsn)
        with conn, conn.cursor() as cur:
            cur.execute("UPDATE review_jobs SET completed_at = now() - interval '8 days' WHERE run_id = 'run_old'")
        conn.close()

        assert cleanup(store, saver, days=7, now=datetime.now(timezone.utc)) == 1
        assert saver.get_tuple(thread_config(old)) is None
        assert saver.get_tuple(thread_config(fresh)) is not None
        assert delete_runs(saver, ["run_missing"]) == 1  # 없는 실행은 그냥 넘어간다


def test_failed_search_is_not_reused(agent_db):
    first, retry = make_job(), make_job(runId="run_ret_002")

    def broken(request):
        raise RuntimeError("색인 없음")

    with open_checkpointer(agent_db) as saver:
        assert evaluate_with_graph(first, broken, unused_judge, AS_OF, checkpointer=saver)["error"]["code"] == \
            "SEARCH_FAILED"
        calls = []

        def search(request):
            calls.append(request)
            return recorded()

        evaluate_with_graph(retry, search, law_judge, AS_OF, checkpointer=saver,
                            previous_run_id=first.run_id, active_index_version=recorded().indexVersion)
    assert len(calls) == 1  # 실패한 검색은 이어 쓰지 않고 다시 찾는다
