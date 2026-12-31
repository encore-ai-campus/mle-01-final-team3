"""guarded_v18(guarded_v17_llm에서 LLM 질문만 뺀 전략)과 guarded_v18_vllm(팀 모델에 묻는 전략) 단위 테스트. 네트워크·DB 없이 돈다."""
from __future__ import annotations

import inspect
import json

import httpx
import pytest

from src.retrieval import search_evidence as se
from src.retrieval.legal_llm_fallback import TeamHypothesizer, llm_fallback_queries
from src.supervisor import review_plan, review_worker


def test_v18_is_selectable_and_default_strategy_is_unchanged():
    assert "guarded_v18" in se.LEGAL_STRATEGIES
    assert "guarded_v18" in review_worker.LEGAL_STRATEGIES
    assert review_worker.DEFAULT_LEGAL_STRATEGY == "guarded_v17_llm"


def test_v18_uses_every_rule_group_of_v17_llm():
    for name in ("_GUARDED", "_V9_SELECTION", "_V10_QUERIES", "_V11_REFERENCES", "_V12_NUTRIENTS", "_V16_RULES",
                 "_V17", "_MEANING_RULES"):
        group = getattr(se, name)
        assert "guarded_v17_llm" in group and "guarded_v18" in group, name


def test_v18_does_not_ask_any_llm():
    assert se._LLM_SUSPECTS == ("guarded_v17_llm", "guarded_v18_vllm")
    assert se._TEAM_LLM == ("guarded_v18_vllm",)
    source = inspect.getsource(se)
    call = source.index("expansions = llm_fallback_queries(")
    assert source[:call].rstrip().endswith("if self.legal_strategy in _LLM_SUSPECTS:")
    assert source.count("llm_fallback_queries(") == 1


def test_v18_has_its_own_recorded_version():
    version = se.strategy_version("guarded_v18")
    assert "v18-meaning-rules-no-llm" in version and "llm-fallback" not in version
    assert version != se.strategy_version("guarded_v17")


def test_v18_never_escalates_to_openai():
    plan = review_plan.default_plan("guarded_v18", supplement_available=True)
    assert plan["llmAllowed"] is False
    assert review_plan.search_openai_calls("guarded_v18") == 0
    assert review_plan.needs_rescue(plan, {"status": "NOT_FOUND", "results": []}, 0) is False


def test_v18_keeps_the_same_search_for_suggestion_check():
    def search(request):
        return request
    assert review_worker._internal_search(object(), search, "guarded_v18") is search


# ---- guarded_v18_vllm: 같은 질문을 팀 모델 서버에 묻는다 ------------------------------------------------

def _team(tmp_path, answer, sent):
    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})
    client = httpx.Client(base_url="http://team-model.test/v1", transport=httpx.MockTransport(handler))
    return TeamHypothesizer(model="qwen25-base", cache_path=tmp_path / "cache.jsonl", client=client, variant="v3")


def test_team_model_request_is_fixed_and_limited_to_listed_codes(tmp_path):
    sent = []
    hyp = _team(tmp_path, json.dumps({"suspects": [{"code": "5-다", "reason": "후기"}], "functional": False}), sent)
    out = llm_fallback_queries("입소문 난 간식", "GENERAL_FOOD", [], set(), hyp)
    assert [q.rule for q in out] == ["llm:5-다"]
    assert sent[0]["model"] == "qwen25-base" and sent[0]["temperature"] == 0
    schema = sent[0]["response_format"]["json_schema"]["schema"]
    codes = schema["properties"]["suspects"]["items"]["properties"]["code"]["enum"]
    assert set(codes) == set(hyp.items) and "functional" in schema["required"]
    assert "4-라" not in hyp.answer_schema("HEALTH_FUNCTIONAL_FOOD")["properties"]["suspects"]["items"][
        "properties"]["code"]["enum"]


def test_unreadable_team_answer_is_not_cached(tmp_path):
    hyp = _team(tmp_path, '{"suspects": [', [])
    assert llm_fallback_queries("입소문 난 간식", "GENERAL_FOOD", [], set(), hyp) == []
    assert hyp.failures == 1 and not hyp.cache_path.exists()


def test_team_answer_without_suspects_is_not_cached_or_retried(tmp_path):
    sent = []
    hyp = _team(tmp_path, json.dumps({"functional": True}), sent)
    assert llm_fallback_queries("입소문 난 간식", "GENERAL_FOOD", [], set(), hyp) == []
    assert len(sent) == 1
    assert hyp.failures == 1 and not hyp._cache and not hyp.cache_path.exists()


@pytest.mark.parametrize("url", ["", "https://api.openai.com/v1"])
def test_team_strategy_never_falls_over_to_openai(tmp_path, monkeypatch, url):
    monkeypatch.setenv("AGENT_MODEL_BASE_URL", url)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    hyp = TeamHypothesizer(cache_path=tmp_path / "cache.jsonl")
    with pytest.raises(RuntimeError):
        hyp.client
    assert llm_fallback_queries("입소문 난 간식", "GENERAL_FOOD", [], set(), hyp) == []
