"""원료 ER 검토 표본은 재현 가능하고 로더 판정이 노출되지 않는다."""

from scripts.prepare_ingredient_er_review import select_rows, review_case


def test_stratified_selection_is_deterministic():
    rows = [{"ingredient_occurrence_id": f"m{i}", "status": "matched", "rule": "exact_name"}
            for i in range(4)] + [
                {"ingredient_occurrence_id": f"u{i}", "status": "unmatched", "rule": None}
                for i in range(4)]
    quotas = {"exact_name": 2, "unmatched": 2}
    first, counts = select_rows(rows, quotas, seed=7)
    second, _ = select_rows(rows, quotas, seed=7)
    assert [r["ingredient_occurrence_id"] for r in first] == [r["ingredient_occurrence_id"] for r in second]
    assert counts == quotas


def test_review_case_hides_loader_decision():
    row = {"ingredient_occurrence_id": "pi-1", "raw_name": "마늘", "ingredient_role": "other",
           "product_chunk_id": "doc:R1", "status": "matched", "rule": "exact_name",
           "masters": [{"ingredient_id": "predicted"}], "review": "미검수"}
    case = review_case(row, "ER0001", [{"ingredient_id": "candidate"}], "제품")
    assert case["candidate_masters"] == [{"ingredient_id": "candidate"}]
    assert case["ai_draft"]["decision"] is None
    assert "status" not in case and "rule" not in case and "masters" not in case
    assert "predicted" not in str(case)
