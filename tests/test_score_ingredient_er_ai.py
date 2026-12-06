"""AI 잠정 라벨과 로더 예측을 별도로 대조한다."""

import pytest

from scripts.score_ingredient_er_ai import score


def test_wrong_link_counts_as_false_positive_and_false_negative():
    report = [{"ingredient_occurrence_id": "pi1", "status": "matched", "rule": "exact_name",
               "masters": [{"ingredient_id": "master-a"}]}]
    review = [{"ingredient_occurrence_id": "pi1", "ai_draft":
               {"decision": "MATCH", "master_id": "master-b"}}]
    manifest = {"population_by_stratum": {"exact_name": 1},
                "sampled_by_stratum": {"exact_name": 1}}
    result = score(report, review, manifest)
    assert result["sample"]["tp"] == 0
    assert result["sample"]["fp"] == 1
    assert result["sample"]["fn"] == 1


def test_missing_ai_draft_cannot_be_scored():
    report = [{"ingredient_occurrence_id": "pi1", "status": "unmatched", "rule": None,
               "masters": []}]
    review = [{"ingredient_occurrence_id": "pi1", "ai_draft": {"decision": None}}]
    manifest = {"population_by_stratum": {"unmatched": 1},
                "sampled_by_stratum": {"unmatched": 1}}
    with pytest.raises(ValueError, match="unlabeled"):
        score(report, review, manifest)
