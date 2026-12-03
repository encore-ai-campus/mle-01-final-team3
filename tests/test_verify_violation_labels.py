"""The post-index check must distinguish code support from exact row recall."""

from scripts.verify_violation_labels import code_rows, summarize_case, summarize_metrics
from scripts.eval_provenance import group_duplicates, overlapping_ids, rank_metrics
from src.supervisor.fixed_review import FixedSearchResult


ROW = "426e03491e10c123:B001:R034"


def _fixed(chunk_id, codes):
    return FixedSearchResult.model_validate({
        "schemaVersion": "1.0", "request": {"title": "제품", "productCategory": "GENERAL_FOOD", "text": "광고"},
        "asOfDate": "2026-12-02", "productFacts": [], "status": "FOUND",
        "targetStatuses": {"LEGAL_PROVISION": "FOUND"},
        "results": [{"resultId": "law:" + chunk_id, "evidenceType": "LEGAL_PROVISION",
                     "documentId": "426e03491e10c123", "chunkId": chunk_id,
                     "documentTitle": "식품 등의 표시ㆍ광고에 관한 법률 시행령", "citation": "별표 1",
                     "quote": "원문", "source": {"url": None}, "allowedCodes": codes}],
    })


def test_label_check_requires_exact_row_for_l08():
    case = {"sample_id": "L08", "violation_type_code": "5-카"}
    other = summarize_case(case, _fixed("426e03491e10c123:B001:R023", ["5-카"]), ROW)
    assert other["code_supported"] is True
    assert other["exact_target_hit"] is False
    exact = summarize_case(case, _fixed("426e03491e10c123:B001:R034", ["5-카"]), ROW)
    assert exact["code_supported"] is True
    assert exact["exact_target_hit"] is True


def test_code_rows_keep_only_unique_single_code_rows():
    codes = {"r1": ["3"], "r2": ["5-가", "5-나"], "r3": ["5-카"], "r4": ["7-가"], "r5": ["7-가"]}
    assert code_rows(codes) == {"3": "r1", "5-카": "r3"}


def test_rank_metrics_count_misses_and_ranks_beyond_k_as_zero():
    m = rank_metrics([1, 2, None, 7])
    assert m == {"n": 4, "hit@1": 1, "hit@5": 2, "mrr@5": round((1 + 0.5) / 4, 4)}


def test_duplicate_ad_copy_is_counted_once():
    cases = [{"sample_id": "L04", "advertisement_copy": "기타가공품에 면역력·피로회복"},
             {"sample_id": "L05", "advertisement_copy": "기타가공품에  면역력·피로회복"},
             {"sample_id": "L08", "advertisement_copy": "보존료 무첨가"}]
    groups = group_duplicates(cases, "sample_id", "advertisement_copy")
    assert groups == {"L04": ["L04", "L05"], "L08": ["L08"]}
    rows = [{"sample_id": s, "code_support_rank": r, "exact_target_chunk": "x", "exact_target_rank": r}
            for s, r in (("L04", 1), ("L05", 1), ("L08", None))]
    metrics = summarize_metrics(rows, groups)
    assert metrics["samples"]["code"]["n"] == 3 and metrics["unique_ad_copy"]["code"]["n"] == 2
    assert metrics["duplicate_groups"] == {"L04": ["L04", "L05"]}


def test_ad_copy_overlap_ignores_quotes_and_punctuation():
    labels = [{"sample_id": "L04", "advertisement_copy": "기타가공품에 면역력·피로회복으로 광고"}]
    assert overlapping_ids("기타가공품에 '면역력' '피로회복'으로 광고", labels, "sample_id", "advertisement_copy") == ["L04"]
    assert overlapping_ids("국내 최초", labels, "sample_id", "advertisement_copy") == []
