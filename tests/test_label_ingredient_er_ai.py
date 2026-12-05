"""외부 AI에는 제품 정보·내부 ID를 보내지 않는다."""

from scripts.label_ingredient_er_ai import apply_answer, payload_case


CASE = {"case_id": "ER0001", "ingredient_occurrence_id": "private-pi",
        "product_name": "private-product", "raw_name": "마늘", "ingredient_role": "other",
        "product_chunk_id": "private-chunk", "candidate_masters": [
            {"ingredient_id": "private-master", "name": "마늘", "kind": "raw_material",
             "recognition_no": None, "source_chunk_id": "master-chunk",
             "source_names": {"RPRSNT_RAWMTRL_NM": "마늘"}}]}


def test_payload_contains_only_source_names_and_anonymous_candidate_tokens():
    payload = payload_case(CASE)
    assert payload["candidates"][0]["token"] == "C1"
    assert "private" not in str(payload)
    assert "ingredient_occurrence_id" not in payload
    assert "case_id" not in payload
    assert "ingredient_role" not in payload


def test_answer_maps_candidate_token_back_locally():
    draft = apply_answer(CASE, {"decision": "MATCH", "candidate_token": "C1",
                                "reason": "원천 대표명이 동일함", "confidence": "high"})
    assert draft["master_id"] == "private-master"
    assert draft["evidence_chunk_ids"] == ["private-chunk", "master-chunk"]
