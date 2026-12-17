"""추천 문구 가짜 Agent가 보내는 결과를 실제 완료 통지 API가 받는지 확인한다. 형식이 바뀌면 여기서 먼저 실패한다."""

import pytest
from fastapi.testclient import TestClient

from app import mock_agent_suggest_dev as mock
from tests.helpers import API, INTERNAL, detail, new_review


def deliver(agent_http, job: dict, mode: str) -> None:
    r = agent_http.post(f"{INTERNAL}/review-runs/{job['runId']}/completion", json=mock.completion(job, mode))
    assert r.status_code == 200, r.text


def ask(mkt, agent, agent_http, rev: str, mode: str, **body) -> dict:
    """추천을 요청하고 가짜 Agent 결과를 받은 뒤 마지막 추천 기록을 돌려준다."""
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs", json=body).status_code == 202
    deliver(agent_http, agent.last(), mode)
    return detail(mkt, rev)["suggestionHistory"][-1]


@pytest.fixture
def rev(mkt, agent, agent_http) -> str:
    review_id, _ = new_review(mkt)
    deliver(agent_http, agent.last(), "auto")
    assert detail(mkt, review_id)["report"]["decision"] == "UNSUITABLE"
    return review_id


@pytest.mark.parametrize(("mode", "outcome", "count"), [
    ("three", "SUGGESTED", 3), ("one", "SUGGESTED", 1), ("info", "NEEDS_INFO", 0), ("unsafe", "SUGGESTION_UNSAFE", 0),
])  # fmt: skip
def test_suggestion_modes(mkt, agent, agent_http, rev, mode, outcome, count):
    result = ask(mkt, agent, agent_http, rev, mode)["suggestion"]
    assert result["outcome"] == outcome and len(result["items"]) == count


@pytest.mark.parametrize("mode", ["privacy", "harmful"])
def test_rejected_modes(mkt, agent, agent_http, rev, mode):
    assert ask(mkt, agent, agent_http, rev, mode)["reply"]["reason"] == mode.upper()


def test_failed_and_silent_modes(mkt, agent, agent_http, rev):
    assert ask(mkt, agent, agent_http, rev, "failed")["error"]["retryable"] is True
    assert mock.completion(agent.last(), "silent") is None


def test_auto_asks_for_missing_info_then_suggests(mkt, agent, agent_http, rev):
    first = ask(mkt, agent, agent_http, rev, "auto", emphasisPoints=["원재료", "섭취 편의"])
    assert [n["code"] for n in first["suggestion"]["neededInfo"]] == ["MAIN_INGREDIENT", "INTAKE_METHOD"]
    info = {"MAIN_INGREDIENT": "여주", "INTAKE_METHOD": "하루 한 포"}
    second = ask(mkt, agent, agent_http, rev, "auto", emphasisPoints=["원재료", "섭취 편의"], additionalProductInfo=info)
    third = ask(mkt, agent, agent_http, rev, "auto", emphasisPoints=["원재료"])  # 저장된 정보를 다시 묻지 않는다
    texts = [item["text"] for h in (second, third) for item in h["suggestion"]["items"]]
    assert len(texts) == len(set(texts)) == 6


def test_recheck_job_gets_report(mkt, agent, agent_http, rev):
    run = ask(mkt, agent, agent_http, rev, "three")["runId"]
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs/{run}/recheck", json={"text": "고른 문구"}).status_code == 202
    deliver(agent_http, agent.last(), "three")
    assert detail(mkt, rev)["report"]["reviewedText"] == "고른 문구"


def test_progress_steps_are_accepted_in_order(mkt, agent, agent_http, rev):
    run = mkt.post(f"{API}/reviews/{rev}/ra-runs").json()["runId"]
    events = [{**e, "occurredAt": "2026-12-17T14:00:00+09:00"} for e in mock.progress_events(agent.last())]
    r = agent_http.post(f"{INTERNAL}/review-runs/{run}/events", json={"events": events})
    assert r.json() == {"stored": 6, "duplicates": 0, "rejected": []}
    items = mkt.get(f"{API}/review-runs/{run}/events").json()["items"]
    assert [e["step"] for e in items] == ["ACCEPTED", "SUGGEST_ANALYZING", "SUGGEST_WRITING"] + ["SUGGEST_CHECKING"] * 3
    assert items[1]["data"]["expressions"] and items[2]["data"] == {"count": 3} and items[4]["data"] == {"current": 2, "total": 3}


def test_wrong_token_is_rejected():
    r = TestClient(mock.app).post("/internal/v1/review-jobs", json={"runId": "r", "stage": "RA_SUGGEST"}, headers={"Authorization": "Bearer x"})
    assert r.status_code == 401
