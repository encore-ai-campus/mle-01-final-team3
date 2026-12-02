"""The post-index check must distinguish code support from exact row recall."""

from scripts.verify_violation_labels import summarize_case
from src.supervisor.fixed_review import FixedSearchResult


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
    other = summarize_case(case, _fixed("426e03491e10c123:B001:R023", ["5-카"]))
    assert other["code_supported"] is True
    assert other["exact_target_hit"] is False
    exact = summarize_case(case, _fixed("426e03491e10c123:B001:R034", ["5-카"]))
    assert exact["code_supported"] is True
    assert exact["exact_target_hit"] is True
