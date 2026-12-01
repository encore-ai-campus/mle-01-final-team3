"""Regression coverage for source-grounded claim -> type -> provision paths."""
from src.data_extraction import pattern_extractor as PE, structured_mapper as SM
from src.data_extraction import llm_verify as LV
import pytest


def chunk(text):
    return {"document_id": "test", "chunk_id": "test:001", "chunk_type": "case", "text": text}


@pytest.mark.parametrize("text", [
    "질병의 예방 및 치료에 효능이 있는 것으로 인식할 우려가 있는 광고",
    "식품 등의 표시·광고에 관한 법률 시행규칙 [별표 7] 행정처분 기준",
    "성매매 광고 및 알선행위",
])
def test_enforcement_description_stays_on_action_and_never_becomes_claim(text):
    rec = SM.extract({**chunk(text), "original_fields": {
        "VILTCN": text, "LAWORD_CD_NM": "식품표시광고법 제8조제1항제1호"}})
    assert not any(e["entity_type"] == "AdvertisementClaim" for e in rec["entities"])
    assert not any(r["predicate"] in {"CONTAINS_EXPRESSION", "INDICATES_RISK_OF"} for r in rec["relationships"])
    action = next(e for e in rec["entities"] if e["entity_type"] == "EnforcementAction")
    assert action["attributes"]["VILTCN"] == text


def test_food_hygiene_punishment_for_sex_ads_is_not_food_advertising():
    rec = SM.extract({**chunk("성매매 광고 및 알선행위"), "original_fields": {
        "VILTCN": "성매매 광고 및 알선행위", "LAWORD_CD_NM": "식품위생법 시행규칙 제89조"}})
    action = next(e for e in rec["entities"] if e["entity_type"] == "EnforcementAction")
    assert action["attributes"]["ad_related"] is False
    assert not any(e["entity_type"] == "AdvertisementClaim" for e in rec["entities"])


def test_quoted_product_in_import_punishment_is_not_an_advertisement_claim():
    text = "‘벨리타FFF 1개월’ 등 11개 제품을 수입신고 하지 아니하고 구매대행한 사실이 있음"
    rec = SM.extract({**chunk(text), "original_fields": {
        "VILTCN": text, "LAWORD_CD_NM": "식품 등의 표시·광고에 관한 법률 제16조"}})
    assert SM.viltcn_claims(text) == []
    assert not any(e["entity_type"] == "AdvertisementClaim" for e in rec["entities"])


def test_case_heading_links_only_to_item_candidate():
    rec = PE.extract_from_chunk(chunk("1. 질병의 예방ㆍ치료에 효능이 있는 것으로 인식할 우려가 있는 광고\n식품을 '당뇨 치료' 등으로 광고"))
    risk = next(r for r in rec["relationships"] if r["predicate"] == "INDICATES_RISK_OF")
    assert risk["object_id"] == "violationtype:법8-1-1"
    assert risk["relationship_status"] == "system_candidate"
    assert any(r["predicate"] == "CLASSIFIED_AS" for r in rec["relationships"])


def test_case_explicit_annex_mok_takes_precedence_over_heading():
    rec = PE.extract_from_chunk(chunk("4. 거짓ㆍ과장된 표시 또는 광고\n식품을 '최고의 효과' 등으로 광고\n☞ 식품표시광고법 제8조제1항제4호 및 시행령 [별표 1] 4. 라."))
    risks = [r for r in rec["relationships"] if r["predicate"] == "INDICATES_RISK_OF"]
    assert [r["object_id"] for r in risks] == ["violationtype:4-라"]


def test_case_no_basis_does_not_guess_type_from_claim_words():
    rec = PE.extract_from_chunk(chunk("식품을 '당뇨 치료' 등으로 광고"))
    assert not any(r["predicate"] == "INDICATES_RISK_OF" for r in rec["relationships"])


def test_other_law_annex_does_not_create_food_label_violation():
    rec = PE.extract_from_chunk(chunk("식품을 '당뇨 치료' 등으로 광고\n☞ 의료법 제8조제1항제1호 [별표 1] 1. 가."))
    assert not any(r["predicate"] == "INDICATES_RISK_OF" for r in rec["relationships"])


def test_annex_heading_between_item_number_and_mok_is_supported():
    rec = PE.extract_from_chunk(chunk("1. 제목광고 : ‘독소배출’\n☞ 식품표시광고법 제8조제1항제4호 거짓·과장된 광고\n○ 식품표시광고법 시행령 [별표 1] 4. 거짓·과장된 광고 라. 신체의 일부 또는 신체"))
    risks = [r for r in rec["relationships"] if r["predicate"] == "INDICATES_RISK_OF"]
    assert [r["object_id"] for r in risks] == ["violationtype:4-라"]


def test_verification_preserves_type_path_and_removes_rejected_claim_edges():
    rec = PE.extract_from_chunk(chunk("1. 질병의 예방ㆍ치료에 효능이 있는 것으로 인식할 우려가 있는 광고\n식품을 '당뇨 치료' 등으로 광고"))
    kept = LV.apply_verdicts(rec, {})
    assert any(r["predicate"] == "INDICATES_RISK_OF" for r in kept["relationships"])
    claim = next(e for e in rec["entities"] if e["entity_type"] == "AdvertisementClaim")
    rejected = LV.apply_verdicts(rec, {claim["mention"]: LV.ClaimVerdict(candidate=claim["mention"], verdict="reject", reason="noise")})
    ids = {e["entity_id"] for e in rejected["entities"]}
    assert all(r["subject_id"] in ids and r["object_id"] in ids for r in rejected["relationships"])
