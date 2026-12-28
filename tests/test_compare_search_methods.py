"""scripts/compare_search_methods.py의 순수 계산 부분 (검색기·모델을 불러오지 않는다)."""
import pytest

from scripts.compare_search_methods import (
    EmptyRetriever, changed_cases, full_metrics, latency, paired_bootstrap, percentile, random_hit, rerank_order, rrf_ids, summarize_set,
)


def test_rrf_ids_sums_reciprocal_ranks_and_breaks_ties_by_id():
    # b: 1/62 + 1/61, a: 1/61 + 1/63, c·d는 한쪽에만 있다
    assert rrf_ids([["a", "b", "c"], ["b", "d", "a"]]) == ["b", "a", "d", "c"]
    assert rrf_ids([["z"], ["a"]]) == ["a", "z"]


def test_rerank_order_keeps_original_order_on_ties():
    assert rerank_order(["x", "a", "m"], {"x": 1.0, "a": 1.0, "m": 2.0}) == ["m", "x", "a"]


def test_full_metrics_counts_evidence_beyond_rank_ten():
    score = {"unitFirstRanks": [2, 12], "firstRelevantRank": 2, "MRR": 0.5, "allRequiredFound": 0,
             **{f"Hit@{k}": int(k >= 2) for k in (1, 3, 5, 10)}, "Recall@5": 0.5, "Recall@10": 0.5}
    result = full_metrics(score)
    assert (result["allRequiredFound"], result["allRequiredFoundAll"], result["RecallAll"]) == (0, 1, 1.0)
    assert full_metrics({**score, "unitFirstRanks": [2, None]})["RecallAll"] == 0.5


def test_percentile_and_latency_average_over_reps():
    assert percentile([1, 2, 3, 4], 0.5) == 2 and percentile([1, 2, 3, 4], 0.95) == 4
    assert latency([[100, 300], [200, 400]]) == {
        "meanMs": 250, "p50Ms": 150, "p95Ms": 350, "perRepMeanMs": [200, 300]}


def test_changed_cases_counts_partial_rep_changes():
    result = changed_cases({"a": 0, "b": 1, "c": 2 / 3}, {"a": 1 / 3, "b": 0, "c": 2 / 3})
    assert result == {"better": 1, "worse": 1, "betterIds": ["a"], "worseIds": ["b"]}


def test_paired_bootstrap_is_repeatable_and_contains_constant_difference():
    assert paired_bootstrap([0.5] * 10, n=100) == {"diff": 0.5, "low": 0.5, "high": 0.5}
    first = paired_bootstrap([1, 0, 0, -1, 1], n=500)
    assert first == paired_bootstrap([1, 0, 0, -1, 1], n=500) and first["low"] <= first["diff"] <= first["high"]


def test_summarize_set_averages_reps_without_counting_them_as_cases():
    def row(value):
        from scripts.compare_search_methods import METRICS
        return {"strict": {m: value for m in METRICS}}
    result = summarize_set({"E": {"q1": [row(1), row(0)], "q2": [row(1), row(1)]}}, "strict")["E"]
    assert (result["n"], result["reps"]) == (2, 2)
    assert result["Hit@5"]["perRepSum"] == [2, 1] and result["Hit@5"]["rate"] == pytest.approx(0.75)


def test_random_hit_is_chance_of_any_relevant_in_top_k():
    assert random_hit(10, 1, 5) == pytest.approx(0.5)
    assert random_hit(4, 2, 2) == pytest.approx(5 / 6)
    assert random_hit(10, 0, 5) == 0


def test_empty_retriever_returns_nothing_but_keeps_other_attributes():
    class Fake:
        chunks = ["a"]

    empty = EmptyRetriever(Fake())
    assert empty.search("광고", k=5, scope="law") == []
    assert empty.chunks == ["a"]
