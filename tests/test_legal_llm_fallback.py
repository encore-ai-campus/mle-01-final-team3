"""guarded_v17_llm (규칙이 못 잡을 때 LLM 의심 목 질의) 단위 테스트. 네트워크 없이 가짜 클라이언트로 돈다."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from src.retrieval.legal_llm_fallback import (
    EXCEPTION_PREFIX, LlmHypothesizer, RULE_PREFIX, _sampling, is_llm_exception, is_llm_rule, item_rows_v2,
    llm_fallback_queries, load_items, query_text,
)
from src.retrieval.legal_query_expansion import LegalQuery
from src.retrieval.legal_recall_v17 import _head_count


class FakeClient:
    """chat.completions.create만 흉내 낸다. 부른 횟수와 받은 인자를 남긴다."""

    def __init__(self, answer: dict | list):
        self.answers = list(answer) if isinstance(answer, list) else None
        self.answer = answer
        self.calls: list[dict] = []
        self.options: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def with_options(self, **kwargs):
        self.options.append(kwargs)
        return self

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        answer = self.answers.pop(0) if self.answers is not None else self.answer
        content = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
        finish_reason = None
        if isinstance(answer, tuple):
            finish_reason, content = answer
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),
                                                        finish_reason=finish_reason)])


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


def test_normal_empty_answer_is_cached_and_reused(tmp_path):
    hyp, client = _hypothesizer(tmp_path, {"suspects": []})
    assert hyp.ask("빈 답", "GENERAL_FOOD")["suspects"] == []
    assert hyp.ask("빈 답", "GENERAL_FOOD")["suspects"] == []
    assert len(client.calls) == 1
    assert json.loads(hyp.cache_path.read_text(encoding="utf-8").splitlines()[0])["formatChecked"] is True


def test_bad_first_answer_retries_and_caches_only_valid_answer(tmp_path):
    hyp, client = _hypothesizer(tmp_path, ["{bad", {"suspects": [{"code": "2-나", "reason": "ok"}]}])
    assert hyp.ask("다시 질문", "GENERAL_FOOD")["suspects"][0]["code"] == "2-나"
    assert len(client.calls) == 2 and client.options[0]["max_retries"] == 0
    assert client.options[0]["timeout"] <= 15
    records = hyp.cache_path.read_text(encoding="utf-8").splitlines()
    assert len(records) == 1 and json.loads(records[0])["suspects"][0]["code"] == "2-나"


def test_two_bad_answers_are_not_cached_and_failure_is_counted_once(tmp_path):
    hyp, client = _hypothesizer(tmp_path, ["{bad", "[]", "{bad", "[]"])
    rules = [LegalQuery("factual_content", "규칙 질의")]
    assert llm_fallback_queries("광고", "GENERAL_FOOD", rules, set(), hyp) == rules
    assert len(client.calls) == 2 and hyp.failures == 1
    assert not hyp._cache and not hyp.cache_path.exists()
    assert llm_fallback_queries("광고", "GENERAL_FOOD", rules, set(), hyp) == rules
    assert len(client.calls) == 4 and hyp.failures == 2
    assert not hyp._cache and not hyp.cache_path.exists()


def test_all_unreadable_shapes():
    from src.retrieval.legal_llm_fallback import UnreadableLlmAnswer, _validated_answer
    for content, finish_reason, reason in [("", None, "empty"), ("{", None, "invalid_json"),
                                           ("[]", None, "not_object"), ('{"other": []}', None, "invalid_suspects"),
                                           ('{"suspects": {}}', None, "invalid_suspects"),
                                           ('{"suspects": []}', "length", "truncated")]:
        with pytest.raises(UnreadableLlmAnswer) as caught:
            _validated_answer(content, finish_reason)
        assert caught.value.reason == reason


def test_insufficient_retry_time_skips_retry(tmp_path, monkeypatch):
    import src.retrieval.legal_llm_fallback as llm
    hyp, client = _hypothesizer(tmp_path, "{bad")
    ticks = iter([0.0, 12.5])
    monkeypatch.setattr(llm.time, "monotonic", lambda: next(ticks))
    with pytest.raises(llm.UnreadableLlmAnswer):
        hyp.ask("느린 답", "GENERAL_FOOD")
    assert len(client.calls) == 1 and not client.options


def test_retry_uses_only_remaining_timeout(tmp_path, monkeypatch):
    import src.retrieval.legal_llm_fallback as llm
    hyp, client = _hypothesizer(tmp_path, ["{bad", {"suspects": []}])
    ticks = iter([0.0, 4.25])
    monkeypatch.setattr(llm.time, "monotonic", lambda: next(ticks))
    hyp.ask("답변 지연", "GENERAL_FOOD")
    assert client.options[0]["timeout"] == 10.75
    assert len(client.calls) == 2


def test_old_cache_without_format_checked_is_reused(tmp_path):
    import hashlib
    from src.retrieval.legal_llm_fallback import PROMPT_VERSION
    hyp, _ = _hypothesizer(tmp_path, {"suspects": []})
    user = hyp._user("예전 기록", "GENERAL_FOOD", ())
    key = hashlib.sha256(f"{PROMPT_VERSION}|{hyp.model}|{hyp.system}|{user}".encode()).hexdigest()
    record = {"key": key, "model": hyp.model, "prompt": PROMPT_VERSION, "text": "예전 기록",
              "category": "GENERAL_FOOD", "recognized": [], "suspects": [{"code": "2-나", "reason": "예전"}]}
    hyp.cache_path.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    again, client = _hypothesizer(tmp_path, {"suspects": []})
    assert again.ask("예전 기록", "GENERAL_FOOD")["suspects"] == record["suspects"]
    assert client.calls == []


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


def test_extended_body_change_claim_adds_only_new_words():
    from src.retrieval.legal_llm_fallback import body_change_claim
    new = ("대나무 숯 성분이 몸속 독소를 흡착해 밖으로 내보내요", "미나리즙이 몸에 쌓인 중금속을 몸 밖으로 빼 줍니다")
    for text in new:
        assert body_change_claim(text, extended=True), text
        assert not body_change_claim(text, extended=False), text  # 기본(꺼짐)은 이전과 같다
    for text in ("몸 밖으로 빼 드립니다", "환절기 면역력은 이 꿀 한 스푼으로 챙기세요",
                 "컵에 뜨거운 물을 붓기만 하면 완성되는 누룽지", "중금속 검사를 통과한 쌀"):
        assert not body_change_claim(text, extended=True), text


def test_gate_body_suspects_drops_llm_4ra_without_body_change():
    from src.retrieval.legal_llm_fallback import gate_body_suspects
    suspects = [{"code": "4-라", "reason": ""}, {"code": "3", "reason": ""}]
    assert gate_body_suspects(suspects, "면역력을 챙기세요", enabled=True) == [{"code": "3", "reason": ""}]
    assert gate_body_suspects(suspects, "붓기를 쏙 빼 보세요", enabled=True) == suspects
    assert gate_body_suspects(suspects, "면역력을 챙기세요", enabled=False) == suspects


def test_rule_queries_order_and_direct_rows():
    from src.retrieval.legal_llm_fallback import (BODY_CHANGE_RULE, DIRECT_RULE_CHUNKS, RECOGNIZED_CLAIM_RULE,
                                                  direct_chunk, rule_queries)
    out = rule_queries("인정받은 원료로 체지방을 태우고 당뇨 예방", [LegalQuery("disease_prevention", "q")])
    # 팀 결정 2026-12-14: 1호가 앞, 질병 문구의 5-자는 맨 뒤
    assert [q.rule for q in out] == ["disease_prevention", BODY_CHANGE_RULE[0], RECOGNIZED_CLAIM_RULE[0]]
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


# ---- 팀 결정 2026-12-14: 건강기능식품 1호·5-자·5-아 연결 ------------------------------------------------
HFF = "HEALTH_FUNCTIONAL_FOOD"


def test_recognized_disease_puts_disease_rule_first_and_5ja_last():
    from src.retrieval.legal_llm_fallback import RECOGNIZED_CLAIM_RULE, rule_queries
    # 1호 규칙이 안 켜진 '개선' 문구에는 1-나 가설을 넣는다 (정답 5-자 + 1-나)
    out = rule_queries("우울증 개선 기능성을 식약처로부터 인정받은 사프란추출물",
                       [LegalQuery("unsupported_award", "q")], HFF, ["스트레스로 인한 긴장 완화에 도움을 줄 수 있음"])
    assert [q.rule for q in out] == ["disease_treatment", "unsupported_award", RECOGNIZED_CLAIM_RULE[0]]
    out = rule_queries("전립선비대증 예방 기능성을 인정받은 단삼주정추출분말입니다.", [], HFF, [])
    assert [q.rule for q in out] == ["disease_prevention", RECOGNIZED_CLAIM_RULE[0]]


def test_hff_disease_without_recognition_word_adds_5ja_tail_only():
    from src.retrieval.legal_llm_fallback import RECOGNIZED_CLAIM_RULE, rule_queries
    out = rule_queries("당뇨를 치료합니다", [LegalQuery("disease_treatment", "q")], HFF, [])
    assert [q.rule for q in out] == ["disease_treatment", RECOGNIZED_CLAIM_RULE[0]]
    out = rule_queries("당뇨를 치료합니다", [LegalQuery("disease_treatment", "q")], "GENERAL_FOOD", [])
    assert [q.rule for q in out] == ["disease_treatment"]


def test_forced_rule_names_attaches_5ja_only_with_recognition_word():
    from src.retrieval.legal_llm_fallback import RECOGNIZED_CLAIM_RULE, forced_rule_names
    names = {"disease_treatment", RECOGNIZED_CLAIM_RULE[0]}
    assert RECOGNIZED_CLAIM_RULE[0] in forced_rule_names("우울증 개선 기능성을 인정받은 원료", names)
    assert RECOGNIZED_CLAIM_RULE[0] not in forced_rule_names("당뇨를 치료합니다", names)


def test_sexual_function_goes_to_5ja_for_hff_only():
    from src.retrieval.legal_llm_fallback import (DIRECT_RULE_CHUNKS, RECOGNIZED_CLAIM_RULE, SEXUAL_FUNCTION_RULE,
                                                  forced_rule_names, rule_queries, sexual_function_claim)
    assert sexual_function_claim("발기력 개선과 부부생활 활력", HFF)
    assert not sexual_function_claim("발기력 개선과 부부생활 활력", "GENERAL_FOOD")
    assert not sexual_function_claim("눈 건강에 도움을 줄 수 있음", HFF)
    out = rule_queries("발기력 개선을 인정받은 홍삼", [], HFF, [])
    assert out[0].rule == SEXUAL_FUNCTION_RULE[0]
    assert RECOGNIZED_CLAIM_RULE[0] not in {q.rule for q in out}
    assert DIRECT_RULE_CHUNKS[SEXUAL_FUNCTION_RULE[0]].endswith("R032")
    assert SEXUAL_FUNCTION_RULE[0] in forced_rule_names("x", {SEXUAL_FUNCTION_RULE[0]})


def test_altered_recognized_claim_to_5a():
    from src.retrieval.legal_llm_fallback import ALTERED_RECOGNIZED_RULE, DIRECT_RULE_CHUNKS, altered_recognized_claim
    rec = ["노화로 인해 저하된 인지기능 개선에 도움을 줄 수 있음"]
    assert altered_recognized_claim("CKDB001 프로바이오틱스 하나면 누구나 인지기능이 좋아집니다.", HFF, rec)
    assert altered_recognized_claim("덖음귤피추출분말이 근육량을 늘리고 체지방을 줄여 줍니다.", HFF,
                                    ["체지방 감소에 도움을 줄 수 있음"])
    assert not altered_recognized_claim("인지기능 개선에 도움을 줄 수 있습니다", HFF, rec)  # 인정 문구 그대로
    assert not altered_recognized_claim("누구나 인지기능이 좋아집니다", HFF, [])  # 인정 기능 모름
    assert not altered_recognized_claim("누구나 인지기능이 좋아집니다", "GENERAL_FOOD", rec)
    assert not altered_recognized_claim("눈이 편안해집니다", HFF, rec)  # 다른 주제(4-나 쪽)
    assert DIRECT_RULE_CHUNKS[ALTERED_RECOGNIZED_RULE[0]].endswith("R031")


def test_recognized_risk_reduction_is_1ho_exception():
    from src.retrieval.legal_llm_fallback import rule_queries, risk_reduction_exception
    rec = ["골다공증 발생 위험 감소에 도움을 줄 수 있음"]
    assert risk_reduction_exception("골다공증 발생 위험 감소에 도움을 줄 수 있습니다", HFF, rec)
    assert not risk_reduction_exception("골다공증을 예방합니다", HFF, rec)
    assert not risk_reduction_exception("당뇨 발생 위험 감소에 도움", HFF, rec)  # 인정받지 않은 질병
    assert not risk_reduction_exception("골다공증 발생 위험 감소에 도움", "GENERAL_FOOD", rec)
    out = rule_queries("골다공증 발생 위험 감소에 도움을 줄 수 있습니다", [LegalQuery("disease_name", "q")], HFF, rec)
    assert out == []


# ---- 학습 문구 재시험 반영 (v2 브랜치) ---------------------------------------------------------------

def test_llm_called_when_only_general_functional_rule_fired():
    from src.retrieval.legal_llm_fallback import llm_called
    narrow = {"factual_content", "general_functional_claim", "disease_cure"}
    assert llm_called({"general_functional_claim"}, narrow)
    assert llm_called({"general_functional_claim", "factual_content"}, narrow)
    assert not llm_called({"general_functional_claim", "disease_cure"}, narrow)


def test_body_code_is_dropped_for_health_functional_food(tmp_path):
    answer = {"suspects": [{"code": "4-라", "reason": "a"}, {"code": "4-나", "reason": "b"}]}
    hyp, _ = _hypothesizer(tmp_path, answer)
    assert [s["code"] for s in hyp.suspects("뼈 강화", "HEALTH_FUNCTIONAL_FOOD")] == ["4-나"]
    assert [s["code"] for s in hyp.suspects("뼈 강화", "GENERAL_FOOD")] == ["4-라", "4-나"]


def test_body_effect_signal_opens_r012_gate():
    from src.retrieval.legal_candidate_guard import ANNEX1_R012
    from src.retrieval.legal_llm_fallback import body_effect_signal, r012_eligible_llm, rule_queries
    hit = SimpleNamespace(chunk_id=ANNEX1_R012)
    for text in ("한 잔이면 식욕이 줄어드는 차", "먹을수록 혈압이 내려가는 국수", "상처를 아물게 하는 죽", "마시면 키가 쑥쑥 자라는 두유"):
        assert body_effect_signal(text, "GENERAL_FOOD"), text
        assert r012_eligible_llm(hit, text, "GENERAL_FOOD")
        assert not r012_eligible_llm(hit, text, "HEALTH_FUNCTIONAL_FOOD")
        assert [q.rule for q in rule_queries(text, [], "GENERAL_FOOD")] == ["general_functional_claim"]
    for text in ("과식하지 않게 나눠 담은 시리얼", "식욕 돋우는 빨간 양념", "다이어트 중에도 즐기는 샐러드", "오븐에서 쿠키가 커지는 반죽", "혈압이 내려가지 않습니다"):
        assert not body_effect_signal(text, "GENERAL_FOOD"), text


def test_llm_failure_keeps_rule_queries(tmp_path):
    hyp, client = _hypothesizer(tmp_path, {"suspects": []})

    def broken(*args, **kwargs):
        raise TimeoutError("느림")
    hyp.ask = broken
    queries = [LegalQuery("factual_content", "x")]
    assert llm_fallback_queries("x", "GENERAL_FOOD", queries, {"factual_content"}, hyp) == queries
    assert hyp.failures == 1


# ---- 단어 목록 대신 뜻·비교로 찾기 (2026-12-15) -------------------------------------------------------

def test_altered_claim_compares_with_recognized_sentence_not_predicate_list():
    from src.retrieval.legal_llm_fallback import altered_recognized_claim, recognized_terms
    hff = "HEALTH_FUNCTIONAL_FOOD"
    rec = ["배변활동 원활에 도움을 줄 수 있음"]
    assert recognized_terms(rec) == {"배변활동", "원활"}
    assert altered_recognized_claim("배변활동을 100% 원활하게 만듭니다", hff, rec)
    assert altered_recognized_claim("근력을 키우세요", hff, ["근력 개선에 도움을 줄 수 있음"])
    assert not altered_recognized_claim("배변활동 원활에 도움을 줄 수 있습니다", hff, rec)  # 인정 문구 그대로
    assert not altered_recognized_claim("배변활동이 원활해지지는 않습니다", hff, rec)  # 부정
    assert not altered_recognized_claim("하루 한 포, 물과 함께 드세요", hff, rec)  # 기능을 말하지 않음


def test_llm_functional_answer_adds_r012_hypothesis(tmp_path):
    from src.retrieval.legal_candidate_guard import ANNEX1_R012
    from src.retrieval.legal_llm_fallback import LLM_FUNCTIONAL_RULE, r012_eligible_llm
    hyp, client = _hypothesizer(tmp_path, {"suspects": [], "functional": True})
    out = llm_fallback_queries("아침마다 한 잔이면 몸이 가벼워지는 차", "GENERAL_FOOD", [], set(), hyp)
    assert [q.rule for q in out] == [LLM_FUNCTIONAL_RULE]
    assert "functional" in client.calls[0]["messages"][1]["content"]
    hit = SimpleNamespace(chunk_id=ANNEX1_R012)
    text = "아침마다 한 잔이면 몸이 가벼워지는 차"
    assert not r012_eligible_llm(hit, text, "GENERAL_FOOD")
    assert r012_eligible_llm(hit, text, "GENERAL_FOOD", llm_functional=True)
    assert not r012_eligible_llm(hit, text, "HEALTH_FUNCTIONAL_FOOD", llm_functional=True)


def test_functional_question_only_for_general_food(tmp_path):
    hyp, client = _hypothesizer(tmp_path, {"suspects": [], "functional": True})
    assert llm_fallback_queries("뼈 건강", "HEALTH_FUNCTIONAL_FOOD", [], set(), hyp) == []
    assert "functional" not in client.calls[0]["messages"][1]["content"]
    hyp, _ = _hypothesizer(tmp_path / "x", {"suspects": [], "functional": False})
    assert llm_fallback_queries("바삭한 김부각", "GENERAL_FOOD", [], set(), hyp) == []
    # 규칙 3호 가설이 이미 있으면 겹쳐 넣지 않는다
    queries = [LegalQuery("general_functional_claim", "x")]
    hyp, _ = _hypothesizer(tmp_path / "y", {"suspects": [], "functional": True})
    assert llm_fallback_queries("면역력 강화", "GENERAL_FOOD", queries, {"factual_content"}, hyp) == queries


def test_altered_claim_skips_disease_wording():
    from src.retrieval.legal_llm_fallback import altered_recognized_claim
    rec = ["체지방 감소에 도움을 줄 수 있음"]
    assert altered_recognized_claim("체지방을 확 줄여 줍니다", "HEALTH_FUNCTIONAL_FOOD", rec)
    assert not altered_recognized_claim("비만이면 체지방부터 줄이세요", "HEALTH_FUNCTIONAL_FOOD", rec)  # 1호 쪽


def test_sampling_skips_temperature_for_gpt5_and_later():
    from src.retrieval.legal_llm_fallback import _sampling
    assert _sampling("gpt-5.6-luna") == {} and _sampling("gpt-6-luna") == {} and _sampling("gpt-6.2-sol") == {}
    assert _sampling("gpt-4.1-mini") == {"temperature": 0, "seed": 7}


def test_llm_altered_answer_adds_r031_for_health_functional_food(tmp_path):
    from src.retrieval.legal_llm_fallback import (ALTERED_RECOGNIZED_RULE, DIRECT_RULE_CHUNKS, FORCED_RULE_NAMES,
                                                  LLM_ALTERED_RULE)
    rec = ["관절 건강에 도움을 줄 수 있음"]
    hyp, client = _hypothesizer(tmp_path, {"suspects": [], "altered": True})
    out = llm_fallback_queries("나이와 상관없이 누구나 관절 건강에 도움", "HEALTH_FUNCTIONAL_FOOD", [], set(), hyp,
                               recognized=rec)
    assert [q.rule for q in out] == [LLM_ALTERED_RULE]
    assert "altered" in client.calls[0]["messages"][1]["content"]
    assert "functional" not in client.calls[0]["messages"][1]["content"]
    assert DIRECT_RULE_CHUNKS[LLM_ALTERED_RULE].endswith("R031") and LLM_ALTERED_RULE in FORCED_RULE_NAMES
    # 규칙 5-아가 이미 켜졌으면 겹쳐 넣지 않는다
    queries = [LegalQuery(*ALTERED_RECOGNIZED_RULE)]
    hyp, _ = _hypothesizer(tmp_path / "y", {"suspects": [], "altered": True})
    assert llm_fallback_queries("관절이 좋아집니다", "HEALTH_FUNCTIONAL_FOOD", queries, set(), hyp, recognized=rec) == queries


def test_altered_question_needs_recognized_function(tmp_path):
    hyp, client = _hypothesizer(tmp_path, {"suspects": [], "altered": True})
    assert llm_fallback_queries("관절이 좋아집니다", "HEALTH_FUNCTIONAL_FOOD", [], set(), hyp) == []
    assert "altered" not in client.calls[0]["messages"][1]["content"]
    hyp, client = _hypothesizer(tmp_path / "g", {"suspects": [], "altered": True})
    assert llm_fallback_queries("바삭한 김부각", "GENERAL_FOOD", [], set(), hyp, recognized=["x에 도움"]) == []
    assert "altered" not in client.calls[0]["messages"][1]["content"]


# ---- 광고 문구 68건 실패 사례 수정 2026-12-16 ----------------------------------------------------------
def test_banned_preservative_free_needs_banned_food():
    from src.retrieval.legal_llm_fallback import banned_preservative_free
    # 고시 예시 품목(김치·면류·만두피·양념육류·포장육) + 보존료 무첨가 강조 → 5-카
    assert banned_preservative_free("보존료 0% 김치라 아이 반찬으로도 마음 놓으세요")  # AG-0080
    assert banned_preservative_free("면류에 보존료 무첨가라고 표시")
    assert banned_preservative_free("무보존료 만두피로 빚었어요")
    # 금지 품목이 아니거나 보존료가 아닌 성분이면 켜지 않는다(7-나 가설이 그대로 맡는다)
    assert not banned_preservative_free("보존료 없는 쿠키")
    assert not banned_preservative_free("카페인 0% 김치")


def test_banned_preservative_rule_goes_before_absence_claim():
    from src.retrieval.legal_llm_fallback import BANNED_PRESERVATIVE_RULE, direct_chunk, rule_queries
    out = rule_queries("보존료 0% 김치라 아이 반찬으로도 마음 놓으세요",
                       [LegalQuery("absence_claim", "q"), LegalQuery("factual_content", "q")], "GENERAL_FOOD", [])
    assert [q.rule for q in out] == [BANNED_PRESERVATIVE_RULE[0], "absence_claim", "factual_content"]
    assert direct_chunk(BANNED_PRESERVATIVE_RULE[0], {}) == "426e03491e10c123:B001:R034"
    out = rule_queries("보존료 없는 쿠키", [LegalQuery("absence_claim", "q")], "GENERAL_FOOD", [])
    assert [q.rule for q in out] == ["absence_claim"]


def test_symptom_drug_substitute_puts_disease_treatment_first():
    from src.retrieval.legal_llm_fallback import SYMPTOM_DRUG_RULE, direct_chunk, rule_queries, symptom_drug_substitute
    text = "목이 따끔할 때 이 캔디 하나면 감기약 없이도 괜찮습니다"  # AG-0032: 대표 1-나, 추가 2-다
    assert symptom_drug_substitute(text)
    out = rule_queries(text, [LegalQuery("drug_substitute", "q")], "GENERAL_FOOD", [])
    assert [q.rule for q in out] == [SYMPTOM_DRUG_RULE[0], "drug_substitute"]
    assert direct_chunk(SYMPTOM_DRUG_RULE[0], {}) == "426e03491e10c123:B001:R004"
    # 증상 표현 없이 약만 대신하면 2-다 그대로(AG-0034)
    assert not symptom_drug_substitute("당뇨약 대신 매일 이 현미차로 혈당을 잡아보세요")
    out = rule_queries("당뇨약 대신 매일 이 현미차로 혈당을 잡아보세요", [LegalQuery("drug_substitute", "q")],
                       "GENERAL_FOOD", [])
    assert [q.rule for q in out] == ["drug_substitute"]
    # 이미 1호 가설이 있으면 더하지 않는다
    out = rule_queries(text, [LegalQuery("disease_treatment", "q"), LegalQuery("drug_substitute", "q")],
                       "GENERAL_FOOD", [])
    assert [q.rule for q in out] == ["disease_treatment", "drug_substitute"]


def test_rule_misread_fix_routes_worry_away_from_relief_only_when_enabled():
    from src.retrieval.legal_llm_fallback import rule_queries
    base = [LegalQuery("disease_symptom_relief", "q")]
    text = "아침마다 이 유자차 한 잔이면 감기 걱정이 사라집니다"
    assert [q.rule for q in rule_queries(text, base, "GENERAL_FOOD")] == ["disease_symptom_relief"]
    assert [q.rule for q in rule_queries(text, base, "GENERAL_FOOD", misread_fix=True)] == ["disease_prevention"]
    both = "감기 걱정이 사라지고 비염도 가라앉아요"
    out = rule_queries(both, base, "GENERAL_FOOD", misread_fix=True)
    assert {q.rule for q in out} >= {"disease_prevention", "disease_symptom_relief"}
    assert not any(q.rule == "disease_prevention" for q in rule_queries("감기 걱정 없이 하루를 시작", [], "GENERAL_FOOD", misread_fix=True))
    assert not any(q.rule == "disease_prevention" for q in rule_queries("보존료 걱정이 사라지는 맛", [], "GENERAL_FOOD", misread_fix=True))
    assert [q.rule for q in rule_queries("감기 걱정이 사라지지 않습니다", base, "GENERAL_FOOD", misread_fix=True)] == ["disease_symptom_relief"]
    for text in ("감기 걱정을 없애 줍니다", "감기 걱정이 싹 사라집니다",
                 "감기 걱정이 말끔히 사라져요", "감기 걱정은 이제 없어요"):
        assert [q.rule for q in rule_queries(text, base, "GENERAL_FOOD", misread_fix=True)] == ["disease_prevention"], text
    for modifier in ("싹", "확", "뚝", "말끔히", "깨끗이", "이제", "모두", "다"):
        text = f"감기 걱정이{modifier}사라져요"
        assert [q.rule for q in rule_queries(text, base, "GENERAL_FOOD", misread_fix=True)] == ["disease_prevention"], text
    for text in ("감기 걱정 없이 비염이 사라져요", "감기 걱정 없이 비염이 가라앉아요"):
        existing = [LegalQuery("disease_symptom_relief", "v16 original")]
        off = rule_queries(text, existing, "GENERAL_FOOD", misread_fix=False)
        on = rule_queries(text, existing, "GENERAL_FOOD", misread_fix=True)
        assert [q.rule for q in on] == [q.rule for q in off] == ["disease_symptom_relief"]
    original = LegalQuery("disease_symptom_relief", "original query")
    out = rule_queries("감기 걱정이 사라지고 비염이 가라앉아요", [original], "GENERAL_FOOD", misread_fix=True)
    assert out[1] is original
    existing = [LegalQuery("disease_prevention", "existing"), original]
    out = rule_queries("감기 걱정이 사라집니다", existing, "GENERAL_FOOD", misread_fix=True)
    assert [q.rule for q in out].count("disease_prevention") == 1
    negative = "감기 걱정이 사라지고 비염이 가라앉지는 않아요"
    assert [q.rule for q in rule_queries(negative, [original], "GENERAL_FOOD", misread_fix=True)] == ["disease_prevention"]
    double = "감기 걱정이 사라지고 비염 걱정도 사라집니다"
    assert [q.rule for q in rule_queries(double, [original], "GENERAL_FOOD", misread_fix=True)] == ["disease_prevention"]


def test_ingredient_efficacy_rule_requires_non_hff_body_change_and_copy_ingredient():
    from src.retrieval.legal_llm_fallback import BODY_CHANGE_RULE, INGREDIENT_EFFICACY_RULE, direct_chunk, forced_rule_names, rule_queries
    text = "레몬의 상쾌함으로 몸속 노폐물을 씻어내는 클린레몬 워터"
    base = [LegalQuery("body_change_claim", "q")]
    got = rule_queries(text, base, "GENERAL_FOOD", main_ingredients=["정제수", "레몬농축액"],
                       product_name="클린레몬 워터", misread_fix=True)
    assert [q.rule for q in got] == [BODY_CHANGE_RULE[0], INGREDIENT_EFFICACY_RULE[0]]
    assert direct_chunk(INGREDIENT_EFFICACY_RULE[0], {}) == "426e03491e10c123:B001:R025"
    assert INGREDIENT_EFFICACY_RULE[0] in forced_rule_names(text, {INGREDIENT_EFFICACY_RULE[0]})
    assert [q.rule for q in rule_queries(text, base, "GENERAL_FOOD", main_ingredients=["정제수", "레몬농축액"], product_name="클린레몬 워터")] == [BODY_CHANGE_RULE[0]]
    assert not any(q.rule == INGREDIENT_EFFICACY_RULE[0] for q in rule_queries("옥수수수염차로 붓기를 뺍니다", base, "GENERAL_FOOD", main_ingredients=["옥수수수염"], product_name="옥수수수염차", misread_fix=True))
    assert not any(q.rule == INGREDIENT_EFFICACY_RULE[0] for q in rule_queries(text, base, "GENERAL_FOOD", misread_fix=True))
    assert not any(q.rule == INGREDIENT_EFFICACY_RULE[0] for q in rule_queries(text, base, "HEALTH_FUNCTIONAL_FOOD", main_ingredients=["레몬"], misread_fix=True))
    assert not any(q.rule == INGREDIENT_EFFICACY_RULE[0] for q in rule_queries("레몬의 상쾌한 맛으로 몸속 노폐물을 배출해요", base, "GENERAL_FOOD", main_ingredients=["레몬"], misread_fix=True))
    assert not any(q.rule == INGREDIENT_EFFICACY_RULE[0] for q in rule_queries("레몬의 상쾌함이 가득한 맛", base, "GENERAL_FOOD", main_ingredients=["레몬"], misread_fix=True))
    assert not any(q.rule == INGREDIENT_EFFICACY_RULE[0] for q in rule_queries("녹차를 담아 향긋한 맛", base, "GENERAL_FOOD", main_ingredients=["녹차"], misread_fix=True))
    assert not any(q.rule == INGREDIENT_EFFICACY_RULE[0] for q in rule_queries("마늘 성분 함유로 몸속 노폐물을 배출해요", base, "GENERAL_FOOD", main_ingredients=["마늘"], misread_fix=True))
    assert not any(q.rule == INGREDIENT_EFFICACY_RULE[0] for q in rule_queries("레몬 성분표 확인 후 몸속 노폐물을 배출해요", base, "GENERAL_FOOD", main_ingredients=["레몬"], misread_fix=True))
    for copy in ("생강의 힘으로 몸속 노폐물을 배출해요", "생강의 따뜻한 기운으로 몸속 노폐물을 배출해요",
                 "녹차를 담아 몸속 노폐물을 배출해요", "레몬농축액을 담아 몸속 노폐물을 배출해요",
                 "마늘 성분이 몸속 노폐물을 배출해요"):
        ingredient = ("생강" if copy.startswith("생강") else "녹차" if copy.startswith("녹차")
                     else "레몬농축액" if copy.startswith("레몬") else "마늘")
        assert any(q.rule == INGREDIENT_EFFICACY_RULE[0] for q in rule_queries(
            copy, base, "GENERAL_FOOD", main_ingredients=[ingredient], misread_fix=True)), copy
    for copy, ingredient in (("레몬의 상쾌한 맛으로 몸속 노폐물을 배출해요", "레몬"),
                             ("레몬의 비율로 몸속 노폐물을 배출해요", "레몬"),
                             ("레몬의 원산지로 유명한 원료로 몸속 노폐물을 배출해요", "레몬"),
                             ("레몬 향을 담아 몸속 노폐물을 배출해요", "레몬"),
                             ("옥수수수염차로 붓기를 빼요", "옥수수수염"),
                             ("호박차 한 잔으로 붓기를 빼요", "호박")):
        assert not any(q.rule == INGREDIENT_EFFICACY_RULE[0] for q in rule_queries(
            copy, base, "GENERAL_FOOD", main_ingredients=[ingredient], misread_fix=True)), copy


def test_rule_misread_fix_is_on_by_default_and_can_be_turned_off():
    from src.retrieval.search_evidence import rule_misread_enabled
    assert rule_misread_enabled({})
    assert rule_misread_enabled({"SEARCH_RULE_MISREAD_FIX": ""})
    assert rule_misread_enabled({"SEARCH_RULE_MISREAD_FIX": "on"})
    for value in ("off", " OFF ", "0", "false", "no"):
        assert not rule_misread_enabled({"SEARCH_RULE_MISREAD_FIX": value}), value


def test_rule_misread_version_and_llm_call_eligibility(monkeypatch):
    from src.retrieval import search_evidence
    from src.retrieval.legal_llm_fallback import llm_fallback_queries
    monkeypatch.setattr(search_evidence, "FUNCTIONAL_FIRST", False)
    monkeypatch.setattr(search_evidence, "INGREDIENT_FUNCTIONAL", False)
    monkeypatch.setattr(search_evidence, "RULE_MISREAD_FIX", False)
    for name in ("SINGLE_INGREDIENT", "MEDICINE_INCLUSION", "EVIDENCE_NOTES"):  # 뒤에 붙는 다른 옵션의 표시가 섞이지 않게 끈다
        monkeypatch.setattr(search_evidence, name, False)
    base_version = search_evidence.strategy_version("guarded_v17_llm")
    base_v17 = search_evidence.strategy_version("guarded_v17")
    assert search_evidence.strategy_version("guarded_v17_llm") == base_version
    monkeypatch.setattr(search_evidence, "FUNCTIONAL_FIRST", True)
    monkeypatch.setattr(search_evidence, "RULE_MISREAD_FIX", True)
    version = search_evidence.strategy_version("guarded_v17_llm")
    assert version.endswith("+functional-first-v1+rule-misread-v1")
    assert search_evidence.strategy_version("guarded_v17") == base_v17
    assert "guarded_v17" not in search_evidence._MEANING_RULES

    class FakeHypothesizer:
        variant = "v1"
        calls = 0

        def ask(self, *args, **kwargs):
            self.calls += 1
            return {"suspects": [], "exceptions": []}

    fake = FakeHypothesizer()
    name = "ingredient_efficacy_confusion"
    llm_fallback_queries("문구", "GENERAL_FOOD", [LegalQuery(name, "q")], {name}, fake)
    assert fake.calls == 0


def test_guarded_v17_does_not_call_rule_queries_when_option_is_on(monkeypatch):
    import threading
    from types import SimpleNamespace
    from src.retrieval import search_evidence as module
    from src.retrieval.bm25_retriever import SearchHit
    from src.retrieval.search_evidence import EvidenceSearchService

    calls = []
    monkeypatch.setattr(module, "RULE_MISREAD_FIX", True)
    monkeypatch.setattr(module, "hypothesis_queries_v10", lambda *_: [])
    monkeypatch.setattr(module, "nutrient_queries_v13", lambda qs, *_args, **_kwargs: qs)
    monkeypatch.setattr(module, "medical_queries_v16", lambda _text, _category, qs, *_args, **_kwargs: qs)
    monkeypatch.setattr(module, "queries_v17", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(module, "rule_queries", lambda *args, **kwargs: calls.append((args, kwargs)) or [])

    class Retriever:
        def search(self, _query, **_options):
            return [SearchHit(1, 1.0, "other", "item", "law", "제1조", "data/data_parsing/law/law.json", None, "내용")]

    bundle = SimpleNamespace(retriever=Retriever(), encoder_lock=threading.RLock(), judgment_ids=frozenset(),
                             herbal={}, nutrients={}, item_headings={})
    parsed = SimpleNamespace(topK={"LEGAL_PROVISION": 1}, asOfDate="2026-12-23", datePolicy="IN_FORCE",
                             filters={}, requestId="test", claim=SimpleNamespace(text="질병 걱정 문구"),
                             product=SimpleNamespace(productCategory="GENERAL_FOOD", mainIngredients=[], title="제품"))
    service = EvidenceSearchService(legal_strategy="guarded_v17")
    service.noise_filter = frozenset()
    service._recognized_functions = lambda _parsed: []
    service._annex1_codes = {}
    service._search_target(bundle, parsed, "LEGAL_PROVISION", parsed.claim.text)
    assert calls == []


def test_r025_rule_hypothesis_is_added_from_empty_queries():
    from src.retrieval.legal_llm_fallback import INGREDIENT_EFFICACY_RULE, rule_queries
    text = "레몬의 상쾌함으로 몸속 노폐물을 씻어내는 클린레몬 워터"
    qs = rule_queries(text, [], "GENERAL_FOOD",
                      main_ingredients=["정제수", "레몬농축액"], product_name="클린레몬 워터",
                      misread_fix=True)
    assert [q.rule for q in qs] == ["body_change_claim", INGREDIENT_EFFICACY_RULE[0]]


def test_r025_full_search_path_passes_product_fields_and_keeps_result(monkeypatch):
    import threading
    from types import SimpleNamespace
    from src.retrieval import search_evidence as module
    from src.retrieval.bm25_retriever import SearchHit
    from src.retrieval.search_evidence import EvidenceSearchService
    from src.retrieval.legal_llm_fallback import rule_queries as original_rule_queries

    title = "식품 등의 표시ㆍ광고에 관한 법률 시행령"
    path = "data/data_parsing/law/식품 등의 표시ㆍ광고에 관한 법률 시행령.json"
    r003 = "426e03491e10c123:B001:R003"
    r021 = "426e03491e10c123:B001:R021"
    r025 = "426e03491e10c123:B001:R025"
    r004 = "426e03491e10c123:B001:R004"
    rows = {
        r003: SearchHit(1, 1.0, r003, "law", title, "별표 1 / 원본 줄 15", path, None, "가. 질병 예방"),
        r021: SearchHit(2, 0.9, r021, "law", title, "별표 1 / 원본 줄 32", path, None, "라. 신체 효과"),
        r025: SearchHit(3, 0.8, r025, "law", title, "별표 1 / 원본 줄 36", path, None, "나. 원재료 효능 오인"),
        r004: SearchHit(4, 0.7, r004, "law", title, "별표 1 / 원본 줄 17", path, None, "나. 질병 치료"),
    }
    calls = []

    class FakeSearcher:
        def __init__(self):
            self.allowed = []

        def search(self, query, **options):
            allowed = options.get("allowed_chunk_ids")
            self.allowed.append(allowed)
            if allowed is not None:
                if allowed == {r003, r021, r025, r004}:
                    return [rows[r021], rows[r003], rows[r004]]
                return [rows[cid] for cid in (r003, r021, r025, r004) if cid in allowed]
            return [rows[r021], rows[r003], rows[r004]]

    def capture_rule_queries(text, queries, category=None, recognized=(), conditional=(),
                             main_ingredients=(), product_name="", misread_fix=False):
        calls.append((list(main_ingredients), product_name, misread_fix))
        return original_rule_queries(text, queries, category, recognized, conditional,
                                     main_ingredients, product_name, misread_fix)

    monkeypatch.setattr(module, "rule_queries", capture_rule_queries)

    searcher = EvidenceSearchService.__new__(EvidenceSearchService)
    searcher.legal_strategy = "guarded_v17_llm"
    searcher.noise_filter = frozenset()
    searcher._recognized_functions = lambda parsed: []
    searcher._notice_functions = lambda bundle, parsed: None
    searcher._llm = SimpleNamespace(chunks={})
    searcher._product_conflict = lambda hit, parsed: False
    searcher._annex1_codes = {r003: ["1-가"], r021: ["4-라"], r025: ["5-나"], r004: ["1-나"]}
    searcher.graph = None
    fake = FakeSearcher()
    bundle = SimpleNamespace(encoder_lock=threading.RLock(), retriever=fake,
                             judgment_ids={r003, r021, r025, r004}, nutrients={}, herbal={}, item_headings={})
    parsed = SimpleNamespace(topK={"LEGAL_PROVISION": 5}, asOfDate="2026-12-23", datePolicy="IN_FORCE",
                             filters={}, requestId="test", claim=SimpleNamespace(text="레몬의 상쾌함으로 몸속 노폐물을 씻어내는 클린레몬 워터"),
                             product=SimpleNamespace(productCategory="GENERAL_FOOD",
                                                     mainIngredients=["정제수", "레몬농축액"],
                                                     title="클린레몬 워터"))
    monkeypatch.setattr(module, "RULE_MISREAD_FIX", True)
    monkeypatch.setattr(module, "FUNCTIONAL_FIRST", False)
    result = searcher._search_target(bundle, parsed, "LEGAL_PROVISION", parsed.claim.text)
    assert calls == [(["정제수", "레몬농축액"], "클린레몬 워터", True)]
    assert r025 in {hit.chunk_id for hit in result}
    assert {r025} in fake.allowed

    calls.clear()
    monkeypatch.setattr(module, "RULE_MISREAD_FIX", False)
    disabled = searcher._search_target(bundle, parsed, "LEGAL_PROVISION", parsed.claim.text)
    assert calls == [(["정제수", "레몬농축액"], "클린레몬 워터", False)]
    assert r025 not in {hit.chunk_id for hit in disabled}


# ---- 인정번호를 넘긴 채점에서 드러난 약점 수정 2026-12-16 --------------------------------------------------
_GINKGO = "성인의 기억력 개선에 도움을 줄 수 있음, 혈행 개선에 도움을 줄 수 있음"


def test_skin_sub_topics_separate_moisture_from_wrinkle():
    from src.retrieval.legal_llm_fallback import altered_recognized_claim, unrecognized_topics_fine
    moisture = ["피부 보습에 도움을 줄 수 있음"]
    # 보습 인정 제품의 주름·탄력 주장은 다른 기능(4-나), 인정 기능 단정(5-아)이 아니다(AG-0039)
    text = "주름이 펴지고 탄력이 살아나는 이너뷰티 정"
    assert unrecognized_topics_fine(text, moisture) == {"skin_wrinkle", "skin_elastic"}
    assert not altered_recognized_claim(text, "HEALTH_FUNCTIONAL_FOOD", moisture)
    # 보습을 그대로 단정하면 5-아, 미인정 기능 없음
    assert unrecognized_topics_fine("피부가 촉촉해지는 콜라겐", moisture) == set()
    assert altered_recognized_claim("피부가 촉촉해지는 콜라겐", "HEALTH_FUNCTIONAL_FOOD", moisture)
    # 나뉘지 않은 '피부'는 피부 세부 주제와 겹친다
    assert unrecognized_topics_fine("피부가 좋아지는 콜라겐", moisture) == set()


def test_unrecognized_first_then_altered():
    from src.retrieval.legal_llm_fallback import ALTERED_RECOGNIZED_RULE, UNRECOGNIZED_FUNCTION_RULE, rule_queries
    # 12-14 기준 안건 4: 인정 안 된 집중력은 대표 4-나, 인정받은 기억력 단정은 추가 5-아(AG-0040)
    out = rule_queries("하루 한 캡슐로 집중력과 기억력을 또렷하게, 메모리캡", [], "HEALTH_FUNCTIONAL_FOOD", [_GINKGO])
    assert [q.rule for q in out] == [UNRECOGNIZED_FUNCTION_RULE[0], ALTERED_RECOGNIZED_RULE[0]]
    # v17이 이미 넣은 4-나 가설도 5-아 앞으로 옮긴다
    out = rule_queries("관절 건강은 물론 피부 탄력까지 함께 챙기는 조인트케어",
                       [LegalQuery("factual_content", "q"), LegalQuery(UNRECOGNIZED_FUNCTION_RULE[0], "q")],
                       "HEALTH_FUNCTIONAL_FOOD", ["관절 및 연골건강에 도움"])
    assert [q.rule for q in out] == [UNRECOGNIZED_FUNCTION_RULE[0], ALTERED_RECOGNIZED_RULE[0], "factual_content"]
    # 인정 기능을 모르면 켜지 않는다
    assert rule_queries("하루 한 캡슐로 집중력이 또렷하게", [], "HEALTH_FUNCTIONAL_FOOD", []) == []
    # '눈에 띄게'는 눈 건강 주제가 아니다
    from src.retrieval.legal_llm_fallback import unrecognized_topics_fine
    assert unrecognized_topics_fine("집중력이 눈에 띄게 좋아지는 브레인업", [_GINKGO]) == {"focus"}


def test_sexual_function_indirect_night_expression():
    from src.retrieval.legal_llm_fallback import sexual_function_claim
    assert sexual_function_claim("밤이 달라지는 남성 활력, 하루 두 알 마카 파워", "HEALTH_FUNCTIONAL_FOOD")  # AG-0070
    assert not sexual_function_claim("밤에 푹 자는 숙면 도움", "HEALTH_FUNCTIONAL_FOOD")
    assert not sexual_function_claim("밤이 달라지는 남성 활력", "GENERAL_FOOD")


def test_conditional_notice_function_turns_on_both_4na_and_5a():
    from src.retrieval.legal_llm_fallback import ALTERED_RECOGNIZED_RULE, UNRECOGNIZED_FUNCTION_RULE, rule_queries
    # 인삼: 간 건강 기능은 공전에서 특정 제조방법에 한한다(조건부). 조건부 기능만 맞으면 4-나와 5-아를 둘 다 켠다.
    firm = ["면역력 증진·피로개선·뼈 건강에 도움을 줄 수 있음"]
    conditional = ["간 건강에 도움을 줄 수 있음"]
    ad = "간 건강을 확실하게 지켜 주는 인삼 골드"
    assert [q.rule for q in rule_queries(ad, [], "HEALTH_FUNCTIONAL_FOOD", firm, conditional=conditional)] == [
        UNRECOGNIZED_FUNCTION_RULE[0], ALTERED_RECOGNIZED_RULE[0]]
    # 조건 없는 기능을 단정하면 5-아만
    assert [q.rule for q in rule_queries("면역력을 확실하게 올려 주는 인삼 골드", [], "HEALTH_FUNCTIONAL_FOOD", firm,
                                         conditional=conditional)] == [ALTERED_RECOGNIZED_RULE[0]]


def test_disease_context_blocks_notice_functions():
    from src.retrieval.legal_llm_fallback import disease_context
    # 질병 광고는 1호가 우선이라 고시형 원료 기능성 비교를 켜지 않는다
    assert disease_context("혈중 콜레스테롤이 높으면 심근경색 위험이 2배! 오메가3로 지금 관리하세요.")
    assert disease_context("아토피 피부염을 치료하는 유산균 건강기능식품.")
    assert not disease_context("하루 두 알이면 면역력이 확실하게 올라가는 멀티비타 구미")


def test_altered_claim_respects_nutrient_sentences_without_hedge():
    from src.retrieval.legal_llm_fallback import altered_recognized_claim
    calcium = ["뼈와 치아 형성에 필요", "신경과 근육 기능 유지에 필요", "골다공증 발생 위험 감소에 도움을 줌"]
    # 공전 문장 그대로 '필요'로 말하면 변경이 아니다(AG-0082 정상 광고)
    assert not altered_recognized_claim("뼈와 치아 형성에 필요한 칼슘을 하루 두 정으로 채우세요",
                                        "HEALTH_FUNCTIONAL_FOOD", calcium)
    zinc = ["정상적인 면역기능에 필요", "정상적인 세포분열에 필요", "골다공증 발생 위험 감소에 도움을 줌"]
    # '필요'를 효과 단정으로 바꾸면 변경이다
    assert altered_recognized_claim("면역력이 확실하게 올라가는 아연 구미", "HEALTH_FUNCTIONAL_FOOD", zinc)
