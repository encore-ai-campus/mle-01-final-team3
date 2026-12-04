import json
from collections import UserDict
from pathlib import Path

import pytest

from scripts.experiment_legal_recall import (
    count_chat_tokens, evaluate, hypothesis_queries, is_penalty_row, narrow_query_heads, preserve_exception,
    guarded_selection, read_inputs, select_laws, stage_ranks,
    weighted_rrf,
)
from src.retrieval.bm25_retriever import SearchHit
from src.retrieval.fusion import rrf_fuse


def hit(cid, *, text="판정 조항", title="시행령"):
    return SearchHit(1, 1.0, cid, "appendix", title, "별표 1",
                     "data/data_parsing/law/test.json", None, text)


def test_weight_one_matches_existing_rrf():
    rankings = {"original": [hit("a"), hit("b")], "derived": [hit("b"), hit("c")]}
    actual = weighted_rrf(rankings)
    expected = rrf_fuse(rankings, k=3)
    assert [h.chunk_id for h in actual] == [h.chunk_id for h in expected]
    assert [h.score for h in actual] == [h.score for h in expected]
    assert weighted_rrf(rankings, derived_weight=.01)[0].chunk_id == "a"


def test_hypotheses_do_not_require_label_and_stay_bounded():
    assert hypothesis_queries("맛있는 과자", "GENERAL_FOOD") == []
    queries = hypothesis_queries("식약처 공식 인증, 완치 보장. 국내 최초 1위", "GENERAL_FOOD")
    assert 1 <= len(queries) <= 3
    assert all(":" not in q.text for q in queries)


@pytest.mark.parametrize("copy,rule", [
    ("혈압이 정상으로 돌아옵니다", "disease_treatment"),
    ("위염으로 고생하던 속, 깨끗하게 낫습니다", "disease_treatment"),
    ("우리 아이 충치 예방 사탕", "disease_prevention"),
    ("복통이 싹 사라지는 음료", "symptom_relief"),
    ("체지방 감소에 도움", "functional_claim"),
    ("수면제를 끊고 이 제품으로", "medicine_confusion"),
    ("타 브랜드 대비 칼슘 함량 30% 높음", "comparative_quantity"),
    ("지방 0% 사과주스", "nutrient_absence"),
    ("칼슘은 뼈와 치아 형성에 필요합니다", "nutrition_function_exception"),
])
def test_additional_hypotheses_from_ad_copy(copy, rule):
    assert rule in [q.rule for q in hypothesis_queries(copy, "GENERAL_FOOD")]


def test_penalty_demotion_only_changes_final_order():
    penalty = hit("p", text="과태료 부과 기준")
    law = hit("l")
    assert is_penalty_row(penalty)
    assert [h.chunk_id for h in select_laws([penalty, law], [], lambda _: [], k=2)] == ["p", "l"]
    assert [h.chunk_id for h in select_laws([penalty, law], [], lambda _: [],
                                           demote_penalties=True, k=2)] == ["l", "p"]


def test_code_support_and_gold_row_are_independent():
    row = {"decision": "UNSUITABLE", "violationCode": "3", "evidenceIds": ["law:gold"]}
    measured = evaluate([hit("other")], row, lambda _: ["3"])
    assert measured["code_supported"] is True
    assert measured["gold_hits"] == 0


def test_r012_metric_uses_full_document_and_chunk_id():
    row = {"decision": "UNSUITABLE", "violationCode": "1-가", "evidenceIds": []}
    assert evaluate([hit("other:B001:R012")], row, lambda _: ["1-가"])["irrelevant_r012"] is False
    assert evaluate([hit("426e03491e10c123:B001:R012")], row,
                    lambda _: ["1-가"])["irrelevant_r012"] is True


def test_stage_ranks_are_diagnostic_only():
    row = {"evidenceIds": ["law:gold"]}
    ranks = stage_ranks(row, [hit("gold")], {"original": [hit("gold")],
                         "hypothesis": [hit("other"), hit("gold")]},
                        [hit("other"), hit("gold")], [hit("other")])
    assert ranks["gold"] == {"original_full": 1, "subset_original": 1,
                              "subset_queries": {"hypothesis": 2},
                              "subset_fused": 2, "final": None}


def test_narrow_heads_keep_derived_candidate_without_losing_fused_pool():
    result = narrow_query_heads({"comparative_quantity": [hit("specific"), hit("other")]},
                                [hit("broad"), hit("specific")])
    assert [item.chunk_id for item in result] == ["specific", "other", "broad"]


def test_exception_slot_preserves_all_existing_codes():
    selected = [hit("law"), hit("irrelevant")]
    codes = lambda item: ["3"] if item.chunk_id == "law" else []
    assert [x.chunk_id for x in preserve_exception(selected, [hit("exception")], codes)] == [
        "law", "exception"]
    assert preserve_exception([hit("law")], [hit("exception")], codes) == [hit("law")]


def test_token_counter_reads_input_ids_from_batch_encoding():
    class Tokenizer:
        chat_template = "template"
        def apply_chat_template(self, *_args, **_kwargs):
            return UserDict({"input_ids": [1, 2, 3, 4], "attention_mask": [1, 1, 1, 1]})

    assert count_chat_tokens(Tokenizer(), [{"role": "user", "content": "hello"}]) == 4


def test_guarded_selection_blocks_r012_without_applicable_function_claim():
    r012 = hit("426e03491e10c123:B001:R012")
    other = hit("other")
    subset = {"original": [r012, other]}
    codes = lambda item: ["3"] if item.chunk_id == r012.chunk_id else []
    for category, copy, reason in [
        ("HEALTH_FUNCTIONAL_FOOD", "건강기능식품", "product_condition"),
        ("GENERAL_FOOD", "바삭한 쿠키", "no_functional_claim"),
    ]:
        selected, rejected = guarded_selection([r012, other], subset, [r012, other], codes,
            ad_text=copy, category=category, mode="all")
        assert r012.chunk_id not in [x.chunk_id for x in selected]
        assert rejected[r012.chunk_id] == reason
    selected, rejected = guarded_selection([r012, other], subset, [r012, other], codes,
        ad_text="면역력 강화, 피로회복", category="GENERAL_FOOD", mode="all")
    assert r012.chunk_id in [x.chunk_id for x in selected]
    assert r012.chunk_id not in rejected


def test_inputs_fail_closed_on_count_and_duplicate_ids(tmp_path: Path):
    path = tmp_path / "rows.jsonl"
    path.write_text("\n".join(json.dumps({"id": "a", "reviewStatus": "APPROVED"}) for _ in range(2)),
                    encoding="utf-8")
    with pytest.raises(ValueError, match="distinct approved"):
        read_inputs([path], 2)
    with pytest.raises(ValueError, match="distinct approved"):
        read_inputs([path], 79)


def test_disease_hypotheses_survive_the_three_query_cap():
    copy = "식약처 공식 인증, 100% 국내산 원료, 타사 제품보다 좋은 당뇨 예방 차"
    rules = [q.rule for q in hypothesis_queries(copy, "GENERAL_FOOD")]
    assert len(rules) == 3
    assert "disease_prevention" in rules
