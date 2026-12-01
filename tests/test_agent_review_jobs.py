from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from src.supervisor.main import create_app, create_app_from_env
from src.supervisor.review_jobs import ReviewJobStore


URL = "/internal/v1/review-jobs"
HEADERS = {"Authorization": "Bearer current-token"}


@pytest.fixture
def job():
    return {
        "schemaVersion": "1.0",
        "runId": "run_001",
        "reviewId": "revw_001",
        "stage": "AI_SCREENING",
        "title": "일반식품 광고",
        "productCategory": "GENERAL_FOOD",
        "channel": "DETAIL_PAGE",
        "mainIngredients": ["쌀"],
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


def test_concurrent_retries_are_claimed_by_one_worker(tmp_path, job):
    db = tmp_path / "jobs.sqlite3"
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


@pytest.mark.parametrize("final_status", ["SUCCEEDED", "FAILED"])
def test_restarting_the_receiver_preserves_queue_and_completed_status(tmp_path, job, final_status):
    db = tmp_path / "jobs.sqlite3"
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


def test_retry_retains_first_payload_and_rejects_reusing_id_for_another_review(tmp_path, job):
    store = ReviewJobStore(tmp_path / "jobs.sqlite3")
    with TestClient(create_app(store, "current-token")) as client:
        assert client.post(URL, headers=HEADERS, json=job).status_code == 202
        assert client.post(URL, headers=HEADERS, json={**job, "text": "다른 요청 본문"}).status_code == 202
        assert client.post(URL, headers=HEADERS, json={**job, "reviewId": "revw_002"}).status_code == 409

    assert store.claim_next().text == job["text"]
    assert store.claim_next() is None


def test_receiver_rejects_unauthorized_requests_and_accepts_rotation_token(tmp_path, job):
    store = ReviewJobStore(tmp_path / "jobs.sqlite3")
    with TestClient(create_app(store, "current-token", "rotation-token")) as client:
        assert client.post(URL, json=job).status_code == 401
        assert client.post(URL, headers={"Authorization": "Bearer wrong"}, json=job).status_code == 401
        assert store.claim_next() is None
        response = client.post(URL, headers={"Authorization": "Bearer rotation-token"}, json=job)
    assert response.status_code == 202
    assert store.claim_next().run_id == job["runId"]


def test_invalid_job_returns_422_without_echoing_signed_attachment_url(tmp_path, job):
    store = ReviewJobStore(tmp_path / "jobs.sqlite3")
    bad_job = {**job, "attachments": [{"url": job["attachments"][0]["url"]}]}
    with TestClient(create_app(store, "current-token")) as client:
        response = client.post(URL, headers=HEADERS, json=bad_job)
    assert response.status_code == 422
    assert "sig=" not in response.text
    assert store.claim_next() is None


@pytest.mark.parametrize("stage", ["RA_SUGGEST", "RA_RECHECK"])
def test_service_factory_accepts_follow_up_payload_without_losing_report_fields(tmp_path, monkeypatch, job, stage):
    path = tmp_path / "jobs.sqlite3"
    monkeypatch.setenv("AGENT_JOB_DB_PATH", str(path))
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
    assert ReviewJobStore(path).claim_next().model_dump(by_alias=True) == payload
