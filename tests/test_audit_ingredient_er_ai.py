"""원천 표기가 뒷받침하지 않는 AI 연결은 보류한다."""

from scripts.audit_ingredient_er_ai import audit_case


def case(raw, *, decision="MATCH", selected="id-a", candidates=None):
    return {"raw_name": raw, "product_chunk_id": "product-chunk",
            "candidate_masters": candidates or [
                {"ingredient_id": "id-a", "name": "마늘", "recognition_no": None,
                 "source_names": {"RPRSNT_RAWMTRL_NM": "마늘"}}],
            "ai_draft": {"decision": decision, "master_id": selected, "reason": "AI 판정",
                         "confidence": "high", "evidence_chunk_ids": ["product-chunk", "master-chunk"]}}


def test_notified_name_cannot_select_recognized_master_without_number():
    row = case("마늘(고시형)", candidates=[
        {"ingredient_id": "id-a", "name": "마늘", "recognition_no": "2020-1",
         "source_names": {"RPRSNT_RAWMTRL_NM": "마늘"}}])
    audited = audit_case(row)
    assert audited["ai_draft"]["decision"] == "UNRESOLVED"
    assert "notified_vs_recognized" in audited["source_audit_flags"]


def test_exact_unique_source_form_remains_match():
    audited = audit_case(case("마늘"))
    assert audited["ai_draft"]["decision"] == "MATCH"
    assert audited["source_audit_flags"] == []


def test_different_source_name_without_number_is_unresolved():
    audited = audit_case(case("마늘추출물"))
    assert audited["ai_draft"]["decision"] == "UNRESOLVED"
    assert "no_exact_source_form" in audited["source_audit_flags"]


def test_full_master_index_ambiguity_is_unresolved():
    audited = audit_case(case("마늘"), exact_master_ids={"id-a", "id-b"})
    assert audited["ai_draft"]["decision"] == "UNRESOLVED"
    assert "multiple_exact_sources_full_index" in audited["source_audit_flags"]
