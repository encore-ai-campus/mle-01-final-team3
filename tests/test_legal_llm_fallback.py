"""guarded_v17_llm (규칙이 못 잡을 때 LLM 의심 목 질의) 단위 테스트. 네트워크 없이 가짜 클라이언트로 돈다."""
from __future__ import annotations

import json
from types import SimpleNamespace

from src.retrieval.legal_llm_fallback import (
    EXCEPTION_PREFIX, LlmHypothesizer, RULE_PREFIX, _sampling, is_llm_exception, is_llm_rule, item_rows_v2,
    llm_fallback_queries, load_items, query_text,
)
from src.retrieval.legal_query_expansion import LegalQuery
from src.retrieval.legal_recall_v17 import _head_count


class FakeClient:
    """chat.completions.create만 흉내 낸다. 부른 횟수와 받은 인자를 남긴다."""

    def __init__(self, answer: dict):
        self.answer = answer
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        message = SimpleNamespace(content=json.dumps(self.answer, ensure_ascii=False))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _hypothesizer(tmp_path, answer, variant="v3", model="gpt-4.1-mini"):
    client = FakeClient(answer)
    return LlmHypothesizer(model=model, cache_path=tmp_path / "cache.jsonl", client=client, variant=variant), client


def test_items_cover_annex1_codes():
    items = load_items()
    assert {"1-가", "2-나", "3", "4-나", "5-라", "7-가", "8"} <= set(items)


def test_query_text_strips_item_marker_and_proviso():
    assert query_text("가. 질병의 발생을 예방한다는 내용의 표시ㆍ광고. 다만, 다음은 제외한다.") == \
        "질병의 발생을 예방한다는 내용의 표시ㆍ광고."


def test_item_rows_v2_splits_item8_and_adds_exceptions():
    rows = item_rows_v2()
    assert len(rows["8"]) == 2  # 머리 행(R039)을 빼고 가목·나목
    assert any("미풍양속" in row for row in rows["8"])
    assert {"예외-3가", "예외-비고1"} <= set(rows)


def test_sampling_skips_temperature_for_gpt5():
    assert _sampling("gpt-5.6-luna") == {}
    assert _sampling("gpt-4.1-mini") == {"temperature": 0, "seed": 7}


def test_ask_filters_unknown_codes_and_caps_count(tmp_path):
    answer = {"suspects": [{"code": "9-가", "reason": "없는 코드"}, {"code": "2-나", "reason": "a"},
                           {"code": "2-나", "reason": "중복"}, {"code": "1-나", "reason": "b"},
                           {"code": "5-라", "reason": "세 번째"}]}
    hyp, _ = _hypothesizer(tmp_path, answer)
    assert [s["code"] for s in hyp.ask("감기약의 한 종류인 유자차", "GENERAL_FOOD")["suspects"]] == ["2-나", "1-나"]


def test_ask_uses_cache_file(tmp_path):
    hyp, client = _hypothesizer(tmp_path, {"suspects": [{"code": "2-나", "reason": "a"}]})
    hyp.ask("감기약의 한 종류인 유자차", "GENERAL_FOOD")
    hyp.ask("감기약의 한 종류인 유자차", "GENERAL_FOOD")
    assert len(client.calls) == 1
    again, client2 = _hypothesizer(tmp_path, {"suspects": []})
    assert again.ask("감기약의 한 종류인 유자차", "GENERAL_FOOD")["suspects"][0]["code"] == "2-나"
    assert client2.calls == []


def test_v3_prompt_includes_recognized_functions(tmp_path):
    hyp, client = _hypothesizer(tmp_path, {"suspects": []}, variant="v3")
    hyp.ask("간 건강에 도움을 줄 수 있습니다", "HEALTH_FUNCTIONAL_FOOD", ["간 건강에 도움을 줄 수 있음"])
    user = client.calls[0]["messages"][1]["content"]
    assert "인정 기능(건강기능식품 인정번호): 간 건강에 도움을 줄 수 있음" in user


def test_no_llm_call_when_narrow_rule_fired(tmp_path):
    hyp, client = _hypothesizer(tmp_path, {"suspects": [{"code": "2-나", "reason": "a"}]})
    queries = [LegalQuery("medicine_identity", "의약품에 포함된다는 내용의 표시 광고")]
    assert llm_fallback_queries("x", "GENERAL_FOOD", queries, {"medicine_identity"}, hyp) == queries
    assert client.calls == []


def test_fallback_queries_use_annex_text_and_split_item8(tmp_path):
    hyp, _ = _hypothesizer(tmp_path, {"suspects": [{"code": "8", "reason": "a"}, {"code": "2-나", "reason": "b"}]})
    broad = [LegalQuery("ingredient_confusion", "원재료 효능 오인")]
    out = llm_fallback_queries("x", "GENERAL_FOOD", broad, set(), hyp)
    assert [q.rule for q in out] == ["llm:8#1", "llm:8#2", "llm:2-나", "ingredient_confusion"]
    assert out[2].text == query_text(hyp.rows["2-나"][0])


def test_v1_merges_item_rows(tmp_path):
    hyp, _ = _hypothesizer(tmp_path, {"suspects": [{"code": "8", "reason": "a"}]}, variant="v1")
    assert [q.rule for q in llm_fallback_queries("x", "GENERAL_FOOD", [], set(), hyp)] == ["llm:8"]


def test_v2_exception_queries(tmp_path):
    hyp, _ = _hypothesizer(tmp_path, {"suspects": [], "exceptions": [{"code": "예외-3가", "reason": "a"}]},
                           variant="v2")
    out = llm_fallback_queries("x", "GENERAL_FOOD", [], set(), hyp)
    assert [q.rule for q in out] == [f"{EXCEPTION_PREFIX}예외-3가"]
    assert is_llm_exception(out[0].rule) and not is_llm_rule(out[0].rule)


def test_llm_rules_reserve_one_head():
    assert _head_count(f"{RULE_PREFIX}2-나") == 1
    assert _head_count("factual_content") == 2
