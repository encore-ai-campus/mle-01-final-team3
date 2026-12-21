import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import psycopg2
import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from src.supervisor.main import create_app, create_app_from_env
from src.supervisor.review_jobs import ReviewJobStore


URL = "/internal/v1/review-jobs"
HEADERS = {"Authorization": "Bearer current-token"}
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def agent_test_url() -> str:
    """Agent 큐 테스트 DB. AGENT_TEST_DATABASE_URL이 없으면 백엔드 DATABASE_URL의 서버에 adguard_agent_test를 만든다."""
    url = os.environ.get("AGENT_TEST_DATABASE_URL")
    if not url:
        base = os.environ.get("DATABASE_URL") or dotenv_values(ROOT / ".env").get("DATABASE_URL")
        if not base:
            pytest.skip("Agent 큐 테스트에는 PostgreSQL이 필요합니다 (AGENT_TEST_DATABASE_URL 또는 최상위 .env의 DATABASE_URL).")
        url = urlunsplit(urlsplit(base)._replace(path="/adguard_agent_test"))
    parts = urlsplit(url.replace("postgresql+psycopg2://", "postgresql://", 1))
    admin = psycopg2.connect(urlunsplit(parts._replace(path="/postgres")))
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (parts.path.lstrip("/"),))
        if cur.fetchone() is None:
            cur.execute(f'CREATE DATABASE "{parts.path.lstrip("/")}"')
    admin.close()
    return url


@pytest.fixture
def agent_db(agent_test_url) -> str:
    """테스트마다 비운 Agent 큐 DB 주소."""
    store = ReviewJobStore(agent_test_url)  # 테이블이 없으면 만든다
    conn = psycopg2.connect(store.dsn)
    with conn, conn.cursor() as cur:
        cur.execute("TRUNCATE review_jobs RESTART IDENTITY")
    conn.close()
    return agent_test_url


@pytest.fixture(params=[None, "2023-40"], ids=["without-recognition-no", "with-recognition-no"])
def job(request):
    return {
        "schemaVersion": "1.0",
        "runId": "run_001",
        "reviewId": "revw_001",
        "stage": "AI_SCREENING",
        "title": "일반식품 광고",
        "productCategory": "HEALTH_FUNCTIONAL_FOOD" if request.param else "GENERAL_FOOD",
        "channel": "DETAIL_PAGE",
        "mainIngredients": ["쌀"],
        "recognitionNo": request.param,
        "text": "첫 문장입니다.\n  둘째 문장입니다.",
        "attachments": [{
            "attachmentId": "att_001",
            "filename": "제품 정보.pdf",
            "url": "https://backend.example.invalid/file?expires=100&sig=abc%2Bdef",
        }],
        "baseReportRunId": None,
        "baseReport": None,
        "initialReport": None,
        "legalOpinion": None,
    }


def test_concurrent_retries_are_claimed_by_one_worker(agent_db, job):
    db = agent_db
    store = ReviewJobStore(db)
    other_store = ReviewJobStore(db)
    apps = [create_app(store, "current-token"), create_app(other_store, "current-token")]
    ready = Barrier(2)

    def submit(app):
        with TestClient(app) as client:
            ready.wait(timeout=10)
            return client.post(URL, headers=HEADERS, json=job)

    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(submit, apps))
        claims = list(workers.map(lambda queue: queue.claim_next(), (store, other_store)))

    assert [response.status_code for response in responses] == [202, 202]
    reserved = [claim for claim in claims if claim is not None]
    assert len(reserved) == 1
    assert reserved[0].model_dump(by_alias=True) == job
    assert store.claim_next() is None

    with TestClient(apps[0]) as client:
        retried = client.post(URL, headers=HEADERS, json=job)
    assert retried.status_code == 202
    assert retried.json()["runStatus"] == "RUNNING"


def test_separate_queue_schema_is_invisible_to_default_workers(agent_db, job):
    from psycopg2 import sql
    from src.supervisor.review_jobs import ReviewJob

    schema = "test_queue_" + uuid4().hex
    conn = psycopg2.connect(ReviewJobStore(agent_db).dsn)
    with conn, conn.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        production = ReviewJobStore(agent_db, queue_schema="public")
        isolated = ReviewJobStore(agent_db, queue_schema=schema)
        isolated.accept(ReviewJob.model_validate(job))
        # 구버전 워커는 search_path를 설정하지 않고 이 쿼리를 실행한다.
        with conn.cursor() as cur:
            cur.execute("SELECT run_id FROM review_jobs WHERE status = 'QUEUED'")
            assert cur.fetchall() == []
        assert production.next_actionable_run_id() is None
        assert production.claim_review(job["runId"]) is None
        assert isolated.next_actionable_run_id() == job["runId"]
        assert isolated.claim_review(job["runId"]).run_id == job["runId"]
    finally:
        with conn, conn.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        conn.close()


def test_missing_queue_schema_fails_closed(agent_db):
    with pytest.raises(RuntimeError, match="schema does not exist"):
        ReviewJobStore(agent_db, queue_schema="missing_" + uuid4().hex)


def test_backend_to_isolated_agent_to_worker_queue(agent_db, job, monkeypatch):
    from psycopg2 import sql

    pytest.importorskip("pydantic_settings")  # 루트 CI에는 백엔드 설정 라이브러리가 없다
    monkeypatch.syspath_prepend(str(ROOT / "src" / "backend"))
    from app.agent import client as backend_client

    schema = "test_queue_" + uuid4().hex
    conn = psycopg2.connect(ReviewJobStore(agent_db).dsn)
    with conn, conn.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        production = ReviewJobStore(agent_db, queue_schema="public")
        isolated = ReviewJobStore(agent_db, queue_schema=schema)
        receiver = TestClient(create_app(isolated, "current-token"))
        monkeypatch.setattr(backend_client.settings, "agent_url", "http://localhost:9000")
        monkeypatch.setattr(backend_client.settings, "agent_test_mode", True)
        monkeypatch.setattr(backend_client.settings, "agent_test_url", "http://localhost:9001")
        monkeypatch.setattr(backend_client.settings, "agent_token", "current-token")

        def post(url, *, json, headers, timeout):
            assert url == "http://localhost:9001/internal/v1/review-jobs"
            return receiver.post("/internal/v1/review-jobs", json=json, headers=headers)

        monkeypatch.setattr(backend_client.httpx, "post", post)
        backend_client.send_review_job(job)
        assert production.next_actionable_run_id() is None
        assert isolated.next_actionable_run_id() == job["runId"]
        assert isolated.claim_review(job["runId"]).run_id == job["runId"]
    finally:
        with conn, conn.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        conn.close()


@pytest.mark.parametrize("final_status", ["SUCCEEDED", "FAILED"])
def test_restarting_the_receiver_preserves_queue_and_completed_status(agent_db, job, final_status):
    db = agent_db
    first_store = ReviewJobStore(db)
    with TestClient(create_app(first_store, "current-token")) as client:
        assert client.post(URL, headers=HEADERS, json=job).status_code == 202

    restarted_store = ReviewJobStore(db)
    assert restarted_store.claim_next().run_id == job["runId"]

    running_store = ReviewJobStore(db)
    with TestClient(create_app(running_store, "current-token")) as client:
        running = client.post(URL, headers=HEADERS, json=job)
        assert running.status_code == 202
        assert running.json()["runStatus"] == "RUNNING"
    assert running_store.claim_next() is None
    assert running_store.mark_completed(job["runId"], final_status)

    last_store = ReviewJobStore(db)
    with TestClient(create_app(last_store, "current-token")) as client:
        completed = client.post(URL, headers=HEADERS, json=job)
        assert completed.status_code == 200
        assert completed.json() == {"runId": job["runId"], "runStatus": final_status}
        new_job = {**job, "runId": "run_002"}
        assert client.post(URL, headers=HEADERS, json=new_job).status_code == 202

    assert last_store.claim_next().run_id == "run_002"
    assert last_store.claim_next() is None


def test_retry_retains_first_payload_and_rejects_reusing_id_for_another_review(agent_db, job):
    store = ReviewJobStore(agent_db)
    with TestClient(create_app(store, "current-token")) as client:
        assert client.post(URL, headers=HEADERS, json=job).status_code == 202
        assert client.post(URL, headers=HEADERS, json={**job, "text": "다른 요청 본문"}).status_code == 202
        assert client.post(URL, headers=HEADERS, json={**job, "reviewId": "revw_002"}).status_code == 409

    assert store.claim_next().text == job["text"]
    assert store.claim_next() is None


def test_receiver_rejects_unauthorized_requests_and_accepts_rotation_token(agent_db, job):
    store = ReviewJobStore(agent_db)
    with TestClient(create_app(store, "current-token", "rotation-token")) as client:
        assert client.post(URL, json=job).status_code == 401
        assert client.post(URL, headers={"Authorization": "Bearer wrong"}, json=job).status_code == 401
        assert store.claim_next() is None
        response = client.post(URL, headers={"Authorization": "Bearer rotation-token"}, json=job)
    assert response.status_code == 202
    assert store.claim_next().run_id == job["runId"]


def test_invalid_job_returns_422_without_echoing_signed_attachment_url(agent_db, job):
    store = ReviewJobStore(agent_db)
    bad_job = {**job, "attachments": [{"url": job["attachments"][0]["url"]}]}
    with TestClient(create_app(store, "current-token")) as client:
        response = client.post(URL, headers=HEADERS, json=bad_job)
    assert response.status_code == 422
    assert "sig=" not in response.text
    assert store.claim_next() is None


@pytest.mark.parametrize("stage", ["RA_SUGGEST", "RA_RECHECK"])
def test_service_factory_accepts_follow_up_payload_without_losing_report_fields(agent_db, monkeypatch, job, stage):
    monkeypatch.setenv("AGENT_DATABASE_URL", agent_db)
    monkeypatch.delenv("DATABASE_URL", raising=False)  # AGENT_TEST_DATABASE_URL이 다른 서버여도 된다
    monkeypatch.setenv("AGENT_TOKEN", "current-token")
    payload = {
        **job,
        "stage": stage,
        "baseReportRunId": "run_prior",
        "baseReport": {"findings": [{"sources": [{"documentVersion": "2026-11판"}]}]},
        "initialReport": {"version": 1} if stage == "RA_SUGGEST" else None,
        "legalOpinion": "표현 확인 요청" if stage == "RA_SUGGEST" else None,
    }
    with TestClient(create_app_from_env()) as client:
        assert client.post(URL, headers=HEADERS, json=payload).status_code == 202
    assert ReviewJobStore(agent_db).claim_next().model_dump(by_alias=True) == payload


@pytest.mark.parametrize("stage", ["AI_SCREENING", "RA_SUGGEST", "RA_RECHECK"])
def test_claim_review_takes_every_stage_once(agent_db, job, stage):
    """워커는 지정한 runId를 단계와 상관없이 한 번만 가져간다. RA_SUGGEST도 큐에 머물지 않는다."""
    store = ReviewJobStore(agent_db)
    payload = {**job, "stage": stage}
    with TestClient(create_app(store, "current-token")) as client:
        assert client.post(URL, headers=HEADERS, json=payload).status_code == 202

    assert store.queued_stage(job["runId"]) == stage
    claimed = store.claim_review(job["runId"])
    assert claimed is not None and claimed.stage == stage
    assert store.queued_stage(job["runId"]) is None
    assert ReviewJobStore(agent_db).claim_review(job["runId"]) is None  # 다른 워커는 다시 가져가지 못한다


def _time_columns(db, run_id):
    conn = psycopg2.connect(ReviewJobStore(db).dsn)
    with conn, conn.cursor() as cur:
        cur.execute("SELECT accepted_at, completed_at, input_sha256 FROM review_jobs WHERE run_id = %s", (run_id,))
        row = cur.fetchone()
    conn.close()
    return row


def test_accept_records_time_and_input_fingerprint_and_completion_records_time(agent_db, job):
    from src.supervisor.review_jobs import ReviewJob, input_fingerprint

    store = ReviewJobStore(agent_db)
    store.accept(ReviewJob.model_validate(job))
    accepted_at, completed_at, fingerprint = _time_columns(agent_db, job["runId"])
    assert accepted_at is not None and completed_at is None
    assert fingerprint == input_fingerprint(ReviewJob.model_validate(job))
    assert 0 <= store.elapsed_seconds(job["runId"]) < 60
    assert store.elapsed_seconds("run_missing") is None

    assert store.claim_review(job["runId"]) is not None
    assert store.mark_completed(job["runId"], "FAILED", None)
    assert _time_columns(agent_db, job["runId"])[1] is not None


def test_previous_attempt_finds_retry_with_same_input_only(agent_db, job):
    from src.supervisor.review_jobs import ReviewJob

    store = ReviewJobStore(agent_db)
    first = ReviewJob.model_validate(job)
    retry = ReviewJob.model_validate({**job, "runId": "run_002"})  # 백엔드 재시도: 입력은 같고 runId만 새것
    edited = ReviewJob.model_validate({**job, "runId": "run_003", "text": "고친 문구입니다."})
    other = ReviewJob.model_validate({**job, "runId": "run_004", "reviewId": "revw_002"})
    for item in (first, retry, edited, other):
        store.accept(item)

    assert store.previous_attempt(first) is None
    assert store.previous_attempt(retry) == "run_001"
    assert store.previous_attempt(edited) is None
    assert store.previous_attempt(other) is None


def test_expired_run_ids_pick_old_delivered_and_stuck_runs(agent_db, job):
    from datetime import datetime, timedelta, timezone

    from src.supervisor.review_jobs import ReviewJob

    store = ReviewJobStore(agent_db)
    ids = ["run_001", "run_002", "run_003", "run_004"]
    for run_id in ids:
        store.accept(ReviewJob.model_validate({**job, "runId": run_id}))
    for run_id in ids[:3]:
        assert store.claim_review(run_id) is not None
    store.mark_completed("run_001", "SUCCEEDED", {"reviewId": "x"})
    store.mark_delivered("run_001")  # 전송 끝
    store.mark_completed("run_002", "FAILED", {"reviewId": "x"})  # 아직 전송 못 함 → 지우지 않는다
    # run_003은 RUNNING인 채 멈춤, run_004는 대기 중

    assert store.expired_run_ids(datetime.now(timezone.utc) - timedelta(days=1)) == []
    assert store.expired_run_ids(datetime.now(timezone.utc) + timedelta(seconds=5)) == ["run_001", "run_003"]


def test_store_reuses_one_connection_and_reconnects_when_it_drops(agent_db, job, monkeypatch):
    """작업마다 새로 연결하지 않는다. 쉬는 동안 연결이 끊기면 다음 작업에서 스스로 다시 연결한다."""
    from src.supervisor import review_jobs

    real_connect, opened = psycopg2.connect, []
    monkeypatch.setattr(review_jobs.psycopg2, "connect", lambda dsn: opened.append(real_connect(dsn)) or opened[-1])
    store = ReviewJobStore(agent_db)
    run_id = store.accept(review_jobs.ReviewJob.model_validate(job)) and job["runId"]
    assert store.next_actionable_run_id() == run_id
    assert store.pending_completion(run_id) is None
    assert len(opened) == 1

    admin = real_connect(store.dsn)
    with admin, admin.cursor() as cur:
        cur.execute("SELECT pg_terminate_backend(%s)", (opened[0].get_backend_pid(),))
    admin.close()
    monkeypatch.setattr(review_jobs, "PING_AFTER_SECONDS", 0)
    assert store.claim_review(run_id).run_id == run_id
    assert len(opened) == 2


def test_run_id_conflict_rolls_back_and_keeps_the_connection_usable(agent_db, job):
    from src.supervisor.review_jobs import ReviewJob, RunIdConflict

    store = ReviewJobStore(agent_db)
    store.accept(ReviewJob.model_validate(job))
    with pytest.raises(RunIdConflict):
        store.accept(ReviewJob.model_validate({**job, "reviewId": "revw_999"}))
    assert store.next_actionable_run_id() == job["runId"]
