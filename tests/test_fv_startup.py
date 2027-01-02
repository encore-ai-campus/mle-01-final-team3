"""제품 사실 확인 프로세스의 준비 상태. 원격 검색·생성은 부르지 않는다."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from src.guardrail import fv_policy, fv_runtime
from src.guardrail.job_guard import JobGuard
from src.supervisor import worker_ready as status


@pytest.fixture
def guard(tmp_path, monkeypatch):
    monkeypatch.setattr(status, "STATUS_PATH", tmp_path / "ready.json")
    monkeypatch.setenv("AGENT_SUGGEST_FINAL_CHECK", "fv18")
    fv_runtime.close()
    yield JobGuard(mode="rules")
    fv_runtime.close()


def test_one_process_is_shared_and_its_death_is_reported(guard):
    assert status.report(guard) and status.read() == (True, "READY")
    child = fv_runtime._child
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: fv_policy.preflight(), range(8)))
    assert fv_runtime._child is child
    child.kill()
    child.wait(timeout=5)
    assert not status.refresh(guard, True)
    assert status.read() == (False, "FV_NOT_READY")
    assert fv_runtime._child is child            # 상태 확인은 새 프로세스를 띄우지 않는다
    with pytest.raises(RuntimeError):
        fv_policy.preflight()
    fv_policy.preflight()                        # 다음 작업이 부르면 다시 뜬다
    assert status.refresh(guard, False) and status.read() == (True, "READY")


def test_failed_start_is_reported_and_does_not_stop_the_worker(guard, monkeypatch):
    def fail():
        raise RuntimeError("offline failure")
    monkeypatch.setattr(fv_policy, "preflight", fail)
    assert not status.report(guard)
    assert status.read() == (False, "FV_INIT_FAILED:RuntimeError")


def test_nothing_is_started_when_the_check_is_off(guard, monkeypatch):
    monkeypatch.setenv("AGENT_SUGGEST_FINAL_CHECK", "rules")
    assert status.report(guard) and fv_runtime._child is None
