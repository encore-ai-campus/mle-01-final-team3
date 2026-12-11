"""백엔드 DB와 Agent DB가 같은 서버인지 검사 (runId 겹침 방지, 12/7 run_003)."""

import pytest

from src.supervisor.review_jobs import check_same_db_server, job_database_url

SHARED_BACKEND = "postgresql+psycopg2://postgres:pw@localhost:5433/adguard"
SHARED_AGENT = "postgresql://agent:pw@localhost:5433/adguard_agent"
LOCAL_BACKEND = "postgresql+psycopg2://postgres:pw@localhost:5432/adguard"


@pytest.mark.parametrize("backend, agent", [
    (SHARED_BACKEND, SHARED_AGENT),  # 둘 다 공유 DB
    (LOCAL_BACKEND, "postgresql://agent:pw@localhost/adguard_agent"),  # 둘 다 로컬, 포트 생략은 5432
    ("postgresql://u:pw@127.0.0.1:5433/adguard", SHARED_AGENT),  # 127.0.0.1과 localhost는 같은 PC
    ("", SHARED_AGENT),  # 백엔드 DB 주소가 없으면 검사하지 않는다
])
def test_same_server_passes(backend, agent):
    check_same_db_server(backend, agent)


def test_mixed_servers_stop_without_showing_password():
    with pytest.raises(RuntimeError, match="다른 서버") as exc:
        check_same_db_server(LOCAL_BACKEND, SHARED_AGENT)
    assert "localhost:5432" in str(exc.value) and "localhost:5433" in str(exc.value)
    assert "pw" not in str(exc.value)


def test_job_database_url_checks_pairing(monkeypatch):
    monkeypatch.setenv("AGENT_DATABASE_URL", SHARED_AGENT)
    monkeypatch.setenv("DATABASE_URL", LOCAL_BACKEND)
    with pytest.raises(RuntimeError, match="다른 서버"):
        job_database_url()
    monkeypatch.setenv("DATABASE_URL", SHARED_BACKEND)
    assert job_database_url() == SHARED_AGENT
