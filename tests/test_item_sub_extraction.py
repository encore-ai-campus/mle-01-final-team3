"""호의N(item_sub)이 그래프 추출 결과에 남는지 (청킹 규칙 합의서 2026-12-22)."""
from src.data_extraction import common as C
from src.data_extraction import legal_parser as L

CHUNK = {"document_id": "c7db9cc3644c38da", "chunk_id": "c7db9cc3644c38da:A002:I005:S002", "chunk_type": "item",
         "article": 2, "article_sub": None, "paragraph": None, "item": 5, "item_sub": 2, "subitem": None,
         "text": "5의2. 예시 본문", "source_path": "x.json", "source_page": None, "source_span": "제2조 제5호의2"}


def test_source_ref_keeps_item_sub():
    assert C.source_ref(CHUNK)["item_sub"] == 2


def test_source_ref_omits_missing_item_sub():
    assert "item_sub" not in C.source_ref({**CHUNK, "item_sub": None})


def test_from_law_chunk_keeps_item_sub():
    out = L.from_law_chunk(CHUNK)
    prov = next(e for e in out["entities"] if e["entity_type"] == "LegalProvision")
    assert prov["attributes"].get("item_sub") == 2
    assert "제5호의2" in prov["mention"]
