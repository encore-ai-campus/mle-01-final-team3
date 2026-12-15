"""큐 워커가 쉬는 틈에 하루 한 번 체크포인트를 지운다 (DB 없이 시계·정리 함수를 바꿔 확인)."""

from contextlib import contextmanager

import pytest

from src.supervisor import checkpoints
from src.supervisor.checkpoints import CLEANUP_EVERY, CLEANUP_RETRY, DailyCleanup


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@contextmanager
def fake_opener(url):
    yield "saver"


@pytest.fixture
def deleted(monkeypatch):
    calls = []

    def cleanup(store, saver, *, days):
        calls.append((store, saver, days))
        return 3

    monkeypatch.setattr(checkpoints, "cleanup", cleanup)
    return calls


def test_cleans_at_first_idle_then_once_a_day(deleted):
    clock = Clock()
    tidy = DailyCleanup("store", "postgresql://x", clock=clock, opener=fake_opener)
    assert tidy() == 3                      # 켜진 뒤 처음 쉬는 틈
    assert tidy() is None                   # 같은 날 다시 쉬어도 지우지 않는다
    clock.now += CLEANUP_EVERY - 1
    assert tidy() is None
    clock.now += 1
    assert tidy() == 3                      # 하루가 지나면 다시
    assert deleted == [("store", "saver", 7), ("store", "saver", 7)]


def test_failure_does_not_stop_worker_and_retries_in_an_hour(deleted):
    clock, attempts = Clock(), []

    @contextmanager
    def broken(url):
        attempts.append(url)
        raise ConnectionError("터널 닫힘")
        yield  # pragma: no cover

    tidy = DailyCleanup("store", "postgresql://x", clock=clock, opener=broken)
    assert tidy() is None                   # 예외를 올리지 않는다
    clock.now += CLEANUP_RETRY - 1
    assert tidy() is None and len(attempts) == 1
    clock.now += 1
    tidy.opener = fake_opener
    assert tidy() == 3                      # 한 시간 뒤 다시 해서 성공


def test_queue_worker_cleans_only_when_checkpointer_is_on(monkeypatch):
    from src.supervisor import queue_worker

    monkeypatch.delenv("DATABASE_URL", raising=False)  # 백엔드 DB 주소 비교를 건너뛴다
    monkeypatch.setenv("AGENT_DATABASE_URL", "postgresql://u:p@h/db")
    monkeypatch.setenv("AGENT_CHECKPOINT", "off")
    assert queue_worker.daily_cleanup("store") is None
    monkeypatch.setenv("AGENT_CHECKPOINT", "on")
    tidy = queue_worker.daily_cleanup("store")
    assert isinstance(tidy, DailyCleanup) and tidy.days == 7
