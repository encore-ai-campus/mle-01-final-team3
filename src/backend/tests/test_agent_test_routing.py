"""백엔드 테스트 인스턴스(agent_test_mode)는 운영 Agent로 대체해 보내지 않는다."""

import httpx
import pytest

from app.agent import client as agent_client
from app.agent.client import send_review_job as real_send_review_job  # autouse 가짜 Agent로 바뀌기 전의 실제 함수


def test_test_instance_routes_initial_and_retry_to_test_agent(monkeypatch):
    calls = []

    def fake_post(url, json, headers, timeout):
        calls.append(url)
        return httpx.Response(202, json={"runId": json["runId"]})

    monkeypatch.setattr(agent_client.settings, "agent_url", "http://localhost:9000")
    monkeypatch.setattr(agent_client.settings, "agent_test_url", "http://127.0.0.1:9001")
    monkeypatch.setattr(agent_client.settings, "agent_test_mode", True)
    monkeypatch.setattr(agent_client.httpx, "post", fake_post)
    real_send_review_job({"runId": "first", "reviewId": "test"})
    real_send_review_job({"runId": "retry", "reviewId": "test"})
    assert calls == ["http://127.0.0.1:9001/internal/v1/review-jobs"] * 2


@pytest.mark.parametrize("target", ["", "http://localhost:9000", "http://127.0.0.1:9000", "https://example.com:9001"])
def test_test_instance_fails_closed_for_invalid_target(monkeypatch, target):
    monkeypatch.setattr(agent_client.settings, "agent_url", "http://localhost:9000")
    monkeypatch.setattr(agent_client.settings, "agent_test_mode", True)
    monkeypatch.setattr(agent_client.settings, "agent_test_url", target)
    monkeypatch.setattr(agent_client.httpx, "post", lambda *args, **kwargs: pytest.fail("must not dispatch"))
    with pytest.raises(agent_client.AgentRejected):
        real_send_review_job({"runId": "first"})
