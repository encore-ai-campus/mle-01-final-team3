"""LLM 법령 후보는 색인에서 조항·판본이 유일할 때만 공식 키를 얻는다."""

from src.data_extraction import llm_ner_re as LLM


def test_exact_unique_citation_gets_official_keys():
    record = {"entities": [
        {"entity_id": "doc-local", "entity_type": "LegalDocument",
         "mention": "건강기능식품에 관한 법률", "official_id": None, "attributes": {}},
        {"entity_id": "prov-local", "entity_type": "LegalProvision",
         "mention": "제15조", "official_id": None, "attributes": {}},
    ]}
    LLM.resolve_exact_legal_entities(record)
    doc, provision = record["entities"]
    assert doc["official_id"] == "0265d6e9e6e846f8"
    assert provision["official_id"] == "0265d6e9e6e846f8:A015"
    assert provision["attributes"]["provision_id"] == "0265d6e9e6e846f8:A015"


def test_ambiguous_law_context_keeps_candidates_unkeyed():
    record = {"entities": [
        {"entity_id": "doc-a", "entity_type": "LegalDocument",
         "mention": "건강기능식품에 관한 법률", "official_id": None, "attributes": {}},
        {"entity_id": "doc-b", "entity_type": "LegalDocument",
         "mention": "식품위생법", "official_id": None, "attributes": {}},
        {"entity_id": "prov", "entity_type": "LegalProvision",
         "mention": "제15조", "official_id": None, "attributes": {}},
    ]}
    LLM.resolve_exact_legal_entities(record)
    assert all(entity["official_id"] is None for entity in record["entities"])
