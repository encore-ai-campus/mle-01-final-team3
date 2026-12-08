"""완료 통지가 409 STATE_CONFLICT로 거절되면(백엔드가 이미 확정한 실행) 전송 완료로 표시하고 넘어간다."""

import httpx
import pytest

from src.supervisor.review_worker import run_one

PENDING = {"schemaVersion": "v1", "reviewId": "rev-1", "runStatus": "SUCCEEDED"}


class PendingStore:
    """저장된 완료 통지가 있는 실행. 모델·검색 없이 재전송 경로만 탄다."""

    def __init__(self):
        self.delivered = []

    def pending_completion(self, run_id):
        return PENDING

    def mark_delivered(self, run_id):
        self.delivered.append(run_id)


def _rejecting_notify(status, body):
    def notify(run_id, payload):
        request = httpx.Request("POST", "http://backend/completion")
        response = httpx.Response(status, json=body, request=request) if isinstance(body, (dict, list)) \
            else httpx.Response(status, text=body, request=request)
        response.raise_for_status()
    return notify


def _judge(*a, **k):
    pytest.fail("재전송 경로에서는 모델을 부르면 안 된다")


def test_state_conflict_marks_delivered_and_continues(caplog):
    store = PendingStore()
    notify = _rejecting_notify(409, {"error": {"code": "STATE_CONFLICT", "message": "이미 확정된 실행입니다."}})

    with caplog.at_level("WARNING"):
        assert run_one(store, "run-late", None, _judge, notify) is True

    assert store.delivered == ["run-late"]
    assert "run-late" in caplog.text and "STATE_CONFLICT" in caplog.text


@pytest.mark.parametrize("status, body", [
    (409, {"error": {"code": "REVIEW_CLOSED"}}),   # 다른 409는 삼키지 않는다
    (409, "not json"),
    (409, {"detail": "x"}),
    (401, {"error": {"code": "UNAUTHORIZED"}}),
    (500, {"error": {"code": "STATE_CONFLICT"}}),  # 상태 코드가 409가 아니면 해당 없음
])
def test_other_errors_still_stop_the_worker(status, body):
    store = PendingStore()

    with pytest.raises(httpx.HTTPStatusError):
        run_one(store, "run-x", None, _judge, _rejecting_notify(status, body))

    assert store.delivered == []
