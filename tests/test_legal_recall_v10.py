"""guarded_v10 가설 질의: 4호·7호 광고 문구 패턴, 순서, 3개 상한, 좁은 가설 집합."""
from src.retrieval.legal_recall_v8 import NARROW_RULES as V8_NARROW, hypothesis_queries, narrow_head_ids
from src.retrieval.legal_recall_v10 import NARROW_RULES, hypothesis_queries_v10

GF = "GENERAL_FOOD"


def rules(text, category=GF):
    return [q.rule for q in hypothesis_queries_v10(text, category)]


def test_new_rules_fire_on_fact_award_comparison_copy():
    assert rules("양배추 착즙액 80 mL가 들어 있습니다.") == ["factual_content"]
    assert rules("제조일로부터 12개월까지 드실 수 있습니다.") == ["factual_content"]
    assert rules("농림축산식품부 장관상을 받은 쌀과자.") == ["award_certification"]
    assert rules("다른 회사 김치보다 두 배 아삭한 포기김치.")[0] == "comparison_target"
    assert rules("시중 유자차보다 유자가 더 많이 든 유자차.") == ["comparison_target"]


def test_plain_copy_adds_nothing_and_matches_v8():
    text = "고소하고 바삭한 현미 과자입니다."
    assert hypothesis_queries_v10(text, GF) == hypothesis_queries(text, GF) == []
    assert rules("더 건강한 하루를 위한 선택") == []  # '보다' 비교 대상 없음


def test_award_rule_replaces_v8_unsupported_award():
    out = rules("식품의약품안전처 인증을 받은 콩국수 면.")
    assert "award_certification" in out and "unsupported_award" not in out


def test_priority_rules_stay_first_and_cap_three():
    out = rules("치매 예방! 다른 제품보다 함량 30% 많고 특허 받은 원료.")
    assert out[0] == "disease_prevention" and len(out) == 3
    assert out[1:] == ["factual_content", "award_certification"]


def test_narrow_set_extends_v8_and_default_unchanged():
    assert V8_NARROW < NARROW_RULES
    assert {"factual_content", "award_certification", "comparison_target"} <= NARROW_RULES

    class Hit:
        def __init__(self, cid):
            self.chunk_id = cid
    rankings = {"comparison_target": [Hit("a"), Hit("b"), Hit("c"), Hit("d")]}
    assert narrow_head_ids(rankings) == set()  # v8 기본값은 새 규칙을 좁은 가설로 보지 않는다
    assert narrow_head_ids(rankings, NARROW_RULES) == {"a", "b", "c"}
