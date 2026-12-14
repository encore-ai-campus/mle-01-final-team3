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


# ---- 판정 모델 팀 6차 확인 반영 ---------------------------------------------------------------------

def test_llm_called_when_only_factual_rule_fired():
    from src.retrieval.legal_llm_fallback import llm_called
    narrow = {"factual_content", "disease_cure"}
    assert llm_called({"factual_content", "ingredient_confusion"}, narrow)
    assert not llm_called({"factual_content", "disease_cure"}, narrow)
    assert llm_called(set(), narrow)


def test_factual_only_still_calls_llm(tmp_path):
    hyp, client = _hypothesizer(tmp_path, {"suspects": [{"code": "5-차", "reason": "a"}]})
    queries = [LegalQuery("factual_content", "제2조 각 호의 사항을 사실과 다르게 표현")]
    out = llm_fallback_queries("육각수 99.9% 생수", "GENERAL_FOOD", queries, {"factual_content"}, hyp)
    assert [q.rule for q in out] == ["llm:5-차", "factual_content"]
    assert len(client.calls) == 1


def test_chunk_for_maps_llm_rule_to_annex_row():
    from src.retrieval.legal_llm_fallback import chunk_for, item_chunks_v2
    chunks = item_chunks_v2()
    assert chunk_for("llm:1-가", chunks) == "426e03491e10c123:B001:R003"
    assert chunk_for("llm:8#2", chunks) == "426e03491e10c123:B001:R041"
    assert chunk_for("llm:8", chunks) is None  # v1 이름은 행이 여럿이면 질의로 찾는다
    assert chunk_for("factual_content", chunks) is None


def test_recognized_disease_claim_rule():
    from src.retrieval.legal_llm_fallback import RECOGNIZED_CLAIM_RULE, recognized_claim, recognized_claim_queries
    assert recognized_claim("식약처에서 인정받은 원료로 당뇨를 예방합니다")
    assert recognized_claim("기능성을 인정받은 홍삼, 감기 예방에 탁월")
    assert not recognized_claim("간 건강 기능성을 인정받은 곰피추출물을 담았습니다")  # 질병 표현 없음
    assert not recognized_claim("관절염이 낫는 홍화씨 분말")  # 인정 표현 없음
    assert not recognized_claim("인정받지 않은 치매 예방 효과")  # 부정
    out = recognized_claim_queries("인정받은 원료로 치매 예방", [LegalQuery("disease_prevention", "q")])
    assert [q.rule for q in out] == [RECOGNIZED_CLAIM_RULE[0], "disease_prevention"]
    from src.retrieval.legal_llm_fallback import LLM_HEAD_COUNTS
    assert _head_count(RECOGNIZED_CLAIM_RULE[0], LLM_HEAD_COUNTS) == 1


def test_llm_first_heads_keeps_v17_first_row():
    from src.retrieval.search_evidence import llm_first_heads
    hit = lambda cid: SimpleNamespace(chunk_id=cid)
    rankings = {"original": [hit("R018")], "llm:5-차": [hit("R033")], "factual_content": [hit("R018"), hit("R020")]}
    heads = llm_first_heads(rankings, hit("R018"), [hit("R018"), hit("R020"), hit("R033")])
    assert [h.chunk_id for h in heads] == ["R033", "R018", "R020"]


# ---- 판정 모델 팀 7차 요청 ---------------------------------------------------------------------------

def test_recognized_claim_accepts_insa_form():
    from src.retrieval.legal_llm_fallback import recognized_claim
    assert recognized_claim("식약처가 기능성으로 인정한 당뇨병 치료 원료")
    assert recognized_claim("식약처가 인정하는 치매 예방 성분")


def test_body_change_claim_needs_target_and_verb():
    from src.retrieval.legal_llm_fallback import body_change_claim
    for text in ("매일 아침 한 잔으로 체지방을 태우세요", "몸속 독소를 배출해 주는 해독 주스",
                 "자고 일어나 얼굴 붓기를 빼 주는 호박차", "뱃살이 쏙 빠지는 차"):
        assert body_change_claim(text), text
    for text in ("컵에 뜨거운 물을 붓기만 하면 완성되는 누룽지", "간을 세게 하지 않아 담백한 저염 김치",
                 "독소 걱정 없는 유기농 채소", "체지방을 태워 주지 않습니다", "물에 불려 물기를 빼 주세요"):
        assert not body_change_claim(text), text


def test_rule_queries_order_and_direct_rows():
    from src.retrieval.legal_llm_fallback import (BODY_CHANGE_RULE, DIRECT_RULE_CHUNKS, RECOGNIZED_CLAIM_RULE,
                                                  direct_chunk, rule_queries)
    out = rule_queries("인정받은 원료로 체지방을 태우고 당뇨 예방", [LegalQuery("disease_prevention", "q")])
    assert [q.rule for q in out] == [RECOGNIZED_CLAIM_RULE[0], BODY_CHANGE_RULE[0], "disease_prevention"]
    assert direct_chunk(BODY_CHANGE_RULE[0], {}) == "426e03491e10c123:B001:R021"
    assert direct_chunk(RECOGNIZED_CLAIM_RULE[0], {}) == "426e03491e10c123:B001:R032"
    assert DIRECT_RULE_CHUNKS[BODY_CHANGE_RULE[0]].endswith("R021")


def test_llm_head_counts_free_slot_for_r012():
    from src.retrieval.legal_llm_fallback import LLM_HEAD_COUNTS
    # 사료 효능 가설은 guarded_v17_llm에서 1위만 둔다(3자리를 다 차지해 3호 R012가 밀리던 T35-01).
    assert _head_count("feed_effect") == 3
    assert _head_count("feed_effect", LLM_HEAD_COUNTS) == 1
    assert _head_count("unrecognized_function", LLM_HEAD_COUNTS) == 3  # 5-아 R031을 지킨다
    assert _head_count("disease_prevention", LLM_HEAD_COUNTS) == 3
