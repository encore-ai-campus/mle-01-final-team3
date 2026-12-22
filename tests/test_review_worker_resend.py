"""워커 main(): 저장한 완료 통지를 재전송할 때는 검색기(모델·색인)를 준비하지 않는다.
추천 문구 생성(RA_SUGGEST)은 최종 검증에 검색기가 필요해 준비한다. 입력 가드레일은 켰을 때(AGENT_INPUT_GUARD) 모든 새 작업에 넘긴다."""

import sys
import types
import os

import pytest

from src.supervisor import review_worker


class FakeStore:
    def __init__(self, pending, stage):
        self.pending, self.stage = pending, stage

    def pending_completion(self, run_id):
        return self.pending

    def queued_stage(self, run_id):
        return None if self.pending is not None else self.stage


@pytest.fixture
def worker(monkeypatch, tmp_path):
    """DB·검색기·백엔드 없이 main()을 돌린다. 검색기 준비와 run_one 호출을 기록한다."""
    calls = {"initialize": 0, "run_one": [], "legal_strategy": [], "retriever": []}
    state = {"pending": None, "init_error": None, "stage": "AI_SCREENING"}

    monkeypatch.setenv("AGENT_TOKEN", "agent-test")
    monkeypatch.setenv("AGENT_DATABASE_URL", "postgresql://unused/agent")
    monkeypatch.delenv("DATABASE_URL", raising=False)  # 셸의 백엔드 DB 주소와 서버 일치 검사를 하지 않는다
    monkeypatch.setattr(review_worker, "ReviewJobStore", lambda url: FakeStore(state["pending"], state["stage"]))

    def initialize_search(index_version, graph_expansion, legal_strategy, retriever):
        calls["initialize"] += 1
        calls["legal_strategy"].append(legal_strategy)
        calls["retriever"].append(retriever)
        if state["init_error"]:
            raise state["init_error"]
        return types.SimpleNamespace(active_index_version="bm25-test+dense-test")

    def search_evidence(request):
        raise AssertionError("이 테스트에서는 검색을 실행하지 않는다")

    fake = types.ModuleType("src.retrieval.search_evidence")
    fake.initialize_search, fake.search_evidence = initialize_search, search_evidence
    monkeypatch.setitem(sys.modules, "src.retrieval.search_evidence", fake)

    def run_one(store, run_id, snapshot, judge, notify, search=None, suggest=None, progress=None, **options):
        calls.setdefault("input_guard", []).append(options.pop("input_guard", None))
        calls["run_one"].append({"run_id": run_id, "search": search})
        calls.setdefault("options", []).append(options)
        calls.setdefault("suggest", []).append(suggest)
        return True

    monkeypatch.setattr(review_worker, "run_one", run_one)

    def run(*flags, pending=None, init_error=None, stage="AI_SCREENING", env_file=None):
        state["pending"], state["init_error"], state["stage"] = pending, init_error, stage
        monkeypatch.setattr(sys, "argv", ["review_worker", "run-1", "--env-file", str(env_file or tmp_path / "none.env"), *flags])
        return review_worker.main()

    run.calls = calls
    return run


def test_resend_skips_search_setup_even_if_it_would_fail(worker):
    code = worker(pending={"reviewId": "r-1"}, init_error=OSError("색인 없음"))

    assert code == 0
    assert worker.calls["initialize"] == 0
    assert worker.calls["run_one"] == [{"run_id": "run-1", "search": None}]


def test_new_job_prepares_search_by_default(worker):
    code = worker()

    assert code == 0
    assert worker.calls["initialize"] == 1
    assert worker.calls["run_one"][0]["search"] is sys.modules["src.retrieval.search_evidence"].search_evidence
    assert worker.calls["legal_strategy"] == ["guarded_v17_llm"]
    assert worker.calls["retriever"] == ["neo4j_fused"]  # 운영 기본 (2026-12-20)


def test_new_job_passes_selected_retriever(worker):
    assert worker("--retriever", "fused") == 0
    assert worker.calls["retriever"] == ["fused"]           # 되돌리기용 선택


def test_process_env_wins_over_env_file_and_env_file_fills_the_rest(worker, monkeypatch, tmp_path):
    env_file = tmp_path / "agent.env"
    env_file.write_text("AGENT_MODEL_BASE_URL=https://file-model.example/v1\nDENSE_VECTOR_BACKEND=numpy\n", encoding="utf-8")
    monkeypatch.setenv("AGENT_MODEL_BASE_URL", "https://process-model.example/v1")
    monkeypatch.setenv("DENSE_VECTOR_BACKEND", "pgvector")
    monkeypatch.delenv("DENSE_VECTOR_BACKEND")  # monkeypatch가 끝나면 원래 값으로 되돌린다

    assert worker(env_file=env_file) == 0
    assert os.environ["AGENT_MODEL_BASE_URL"] == "https://process-model.example/v1"
    assert os.environ["DENSE_VECTOR_BACKEND"] == "numpy"


def test_legal_strategy_env_override_and_names_match_search_module(worker, monkeypatch):
    import importlib.util
    from pathlib import Path

    monkeypatch.setenv("SEARCH_LEGAL_STRATEGY", "guarded_v17")
    worker()
    assert worker.calls["legal_strategy"] == ["guarded_v17"]
    source = Path(importlib.util.find_spec("src.retrieval").submodule_search_locations[0]) / "search_evidence.py"
    block = source.read_text(encoding="utf-8").split("LEGAL_STRATEGIES = (", 1)[1].split(")", 1)[0]
    assert tuple(part.strip().strip('"') for part in block.split(",") if part.strip()) == review_worker.LEGAL_STRATEGIES


def test_legal_strategy_can_roll_back_to_v7_1(worker):
    assert worker("--legal-strategy", "v7.1") == 0
    assert worker.calls["legal_strategy"] == ["v7.1"]


def test_new_job_stops_before_work_when_search_setup_fails(worker):
    code = worker(init_error=OSError("색인 없음"))

    assert code == 1
    assert worker.calls["run_one"] == []


def test_fixed_mode_never_prepares_search(worker):
    assert worker("--search", "fixed") == 0
    assert worker.calls["initialize"] == 0
    assert worker.calls["run_one"][0]["search"] is None


def test_suggest_job_prepares_search_for_final_check_by_default(worker, monkeypatch):
    monkeypatch.delenv("AGENT_SUGGEST_CHECK_ATTEMPTS", raising=False)  # 기본: 처음 생성 포함 최대 2회, 매번 검증
    assert worker(stage="RA_SUGGEST") == 0
    assert worker.calls["initialize"] == 1
    extra = worker.calls["options"][0]
    assert callable(extra["suggest_check"]) and extra["suggest_attempts"] == 2
    assert callable(worker.calls["suggest"][0])  # 추천 모델 호출 함수도 넘긴다


def test_suggest_job_stops_when_search_for_final_check_cannot_be_prepared(worker):
    assert worker(stage="RA_SUGGEST", init_error=OSError("색인 없음")) == 1
    assert worker.calls["run_one"] == []


def test_suggest_final_check_does_not_use_the_external_llm_strategy(worker, monkeypatch):
    """guarded_v17_llm으로 설정해도 추천 문구 검증 검색은 OpenAI를 부르지 않는 guarded_v17로 한다."""
    service = types.SimpleNamespace(legal_strategy="guarded_v17_llm")
    seen = []

    def search(request, **kwargs):
        seen.append(service.legal_strategy)
        return "response"

    internal = review_worker._internal_search(service, search, "guarded_v17_llm")
    assert internal("request") == "response"
    assert seen == ["guarded_v17"] and service.legal_strategy == "guarded_v17_llm"  # 검색이 끝나면 되돌린다
    assert review_worker._internal_search(service, search, "guarded_v17") is search


def test_input_guard_uses_rules_without_the_optional_model(worker, monkeypatch):
    monkeypatch.delenv("AGENT_INPUT_GUARD", raising=False)
    assert worker() == 0
    assert callable(worker.calls["input_guard"][0])


def test_every_new_job_gets_the_input_guard_when_turned_on(worker, monkeypatch):
    monkeypatch.setenv("AGENT_INPUT_GUARD", "model")
    for stage in ("AI_SCREENING", "RA_RECHECK", "RA_SUGGEST"):
        assert worker(stage=stage) == 0
    assert len(worker.calls["input_guard"]) == 3 and all(callable(guard) for guard in worker.calls["input_guard"])


def test_rechecks_still_prepare_search(worker):
    assert worker(stage="RA_RECHECK") == 0
    assert worker.calls["initialize"] == 1


def test_suggest_job_prepares_search_when_suggestion_check_is_on(worker, monkeypatch):
    monkeypatch.setenv("AGENT_SUGGEST_CHECK_ATTEMPTS", "3")
    assert worker(stage="RA_SUGGEST") == 0
    assert worker.calls["initialize"] == 1
    extra = worker.calls["options"][0]
    assert callable(extra["suggest_check"]) and extra["suggest_attempts"] == 3


def test_judgment_jobs_get_no_suggestion_check(worker):
    assert worker(stage="RA_RECHECK") == 0
    assert worker.calls["options"] == [{}]


def test_graph_switch_is_off_by_default_and_passed_only_when_on(worker, monkeypatch):
    monkeypatch.delenv("AGENT_REVIEW_GRAPH", raising=False)
    assert worker() == 0
    assert worker.calls["options"][-1] == {}  # 기본 호출은 이전과 같다

    monkeypatch.setenv("AGENT_REVIEW_GRAPH", "ON")
    assert worker() == 0
    assert worker.calls["options"][-1] == {
        "use_graph": True, "active_index_version": "bm25-test+dense-test",
    }
