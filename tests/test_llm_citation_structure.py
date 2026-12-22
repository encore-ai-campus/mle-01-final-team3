"""본문 조항 인용 → LegalDocument + LegalProvision + PART_OF (팀 결정 2026-12-02, 라벨링 기준 v2 §4.1-6)."""
from src.data_extraction import llm_ner_re as M

TEXT = ("아. “위해요소”란 법 제23조, 「식품위생법 」 제4조 및 「축산물 위생관        \n  리법」 제33조에서 "
        "정하고 있는 인체의 건강을 해할 우려가 있는 인자를 말한다.")
CHUNK = {"document_id": "c7db", "chunk_id": "c7db:B005:R010", "chunk_type": "appendix", "text": TEXT,
         "source_path": "x.pdf", "source_page": 1}


def _summary(rec):
    ents = {e["entity_id"]: (e["entity_type"], e["mention"]) for e in rec["entities"]}
    rels = {(ents[r["subject_id"]], r["predicate"], ents[r["object_id"]]) for r in rec["relationships"]}
    return sorted(ents.values()), rels


def test_citations_split_into_document_provision_part_of():
    llm = M.LLMExtraction(entities=[
        M.LLMEntity(temp_id="e1", entity_type="LegalProvision", mention="제23조", evidence_quote="법 제23조"),
        M.LLMEntity(temp_id="e2", entity_type="LegalDocument", mention="식품위생법", evidence_quote="제4조"),
        M.LLMEntity(temp_id="e3", entity_type="LegalProvision", mention="제4조", evidence_quote="제4조"),
    ], relationships=[  # LLM 이 조항을 엉뚱한 법령에 이은 경우 → 버린다
        M.LLMRel(subject="e1", predicate="PART_OF", object="e2", evidence_quote="제4조"),
    ])
    ents, rels = _summary(M._to_result(CHUNK, llm))
    assert ents == sorted([("LegalProvision", "법 제23조"), ("LegalProvision", "제4조"),
                           ("LegalDocument", "식품위생법"), ("LegalProvision", "제33조"),
                           ("LegalDocument", "축산물 위생관리법")])
    assert rels == {(("LegalProvision", "제4조"), "PART_OF", ("LegalDocument", "식품위생법")),
                    (("LegalProvision", "제33조"), "PART_OF", ("LegalDocument", "축산물 위생관리법"))}


def test_provision_label():
    assert M.provision_label({"article": 41, "article_sub": 2, "paragraph": 1, "item": 3, "subitem": "가"}) \
        == "제41조의2제1항제3호가목"


def test_provision_label_item_sub():
    assert M.provision_label({"article": 2, "item": 5, "item_sub": 2, "subitem": "가"}) == "제2조제5호의2가목"
