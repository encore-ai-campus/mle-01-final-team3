"""백엔드 테스트 인스턴스는 운영 큐로 폴백하지 않는다."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "backend"))
from app.agent import client  # noqa: E402


def test_test_instance_routes_initial_and_retry_to_test_agent(monkeypatch):
    calls = []
    monkeypatch.setattr(client.settings, "agent_url", "http://localhost:9000")
    monkeypatch.setattr(client.settings, "agent_test_url", "http://127.0.0.1:9001")
    monkeypatch.setattr(client.settings, "agent_test_mode", True)
    monkeypatch.setattr(client.httpx, "post", lambda url, **kwargs: calls.append((url, kwargs["json"])) or type("Response", (), {"status_code": 202})())
    client.send_review_job({"runId": "first", "reviewId": "test"})
    client.send_review_job({"runId": "retry", "reviewId": "test"})
    assert [entry[0] for entry in calls] == ["http://127.0.0.1:9001/internal/v1/review-jobs"] * 2


@pytest.mark.parametrize("target", ["", "http://localhost:9000", "http://127.0.0.1:9000", "https://example.com:9001"])
def test_test_instance_fails_closed_for_invalid_target(monkeypatch, target):
    monkeypatch.setattr(client.settings, "agent_url", "http://localhost:9000")
    monkeypatch.setattr(client.settings, "agent_test_mode", True)
    monkeypatch.setattr(client.settings, "agent_test_url", target)
    monkeypatch.setattr(client.httpx, "post", lambda *args, **kwargs: pytest.fail("must not dispatch"))
    with pytest.raises(client.AgentRejected):
        client.send_review_job({"runId": "first"})


def test_default_instance_routes_to_production_agent(monkeypatch):
    calls = []
    monkeypatch.setattr(client.settings, "agent_url", "http://localhost:9000")
    monkeypatch.setattr(client.settings, "agent_test_mode", False)
    monkeypatch.setattr(client.httpx, "post", lambda url, **kwargs: calls.append(url) or type("Response", (), {"status_code": 202})())
    client.send_review_job({"runId": "normal"})
    assert calls == ["http://localhost:9000/internal/v1/review-jobs"]
