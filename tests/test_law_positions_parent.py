"""장 제목 청크가 guide 로 바뀔 때 그 아래 항·호 청크의 부모가 실제 조문으로 옮겨지는지."""
from src.data_chunking.law_positions import normalize_positions


def _rows(heading_type="article"):
    return [
        {"document_id": "d", "chunk_id": "d:A005", "chunk_type": heading_type, "article": 5 if heading_type == "article" else None,
         "parent_id": None, "text": "제2장 방문판매 및 전화권유판매"},
        {"document_id": "d", "chunk_id": "d:A005:V002", "chunk_type": "article", "article": 5, "parent_id": None,
         "text": "제5조(방문판매업자등의 신고 등)"},
        {"document_id": "d", "chunk_id": "d:A005:P001", "chunk_type": "paragraph", "article": 5, "paragraph": 1,
         "parent_id": "d:A005", "text": "① 방문판매업자 또는 …"},
        {"document_id": "d", "chunk_id": "d:A005:P001:I001", "chunk_type": "item", "article": 5, "paragraph": 1, "item": 1,
         "parent_id": "d:A005:P001", "text": "1. …"},
    ]


def test_children_of_heading_move_to_real_article():
    out = {r["chunk_id"]: r for r in normalize_positions(_rows())}
    assert out["d:A005"]["chunk_type"] == "guide"
    assert out["d:A005:P001"]["parent_id"] == "d:A005:V002"
    assert out["d:A005:P001:I001"]["parent_id"] == "d:A005:P001"   # 항 아래 호는 그대로


def test_rerun_on_already_converted_heading_is_idempotent():
    once = list(normalize_positions(_rows()))
    twice = {r["chunk_id"]: r for r in normalize_positions(once)}
    assert twice["d:A005:P001"]["parent_id"] == "d:A005:V002"
    # 이미 guide 로 바뀐 입력(재청킹 결과)에서도 같은 결과
    from_guide = {r["chunk_id"]: r for r in normalize_positions(_rows(heading_type="guide"))}
    assert from_guide["d:A005:P001"]["parent_id"] == "d:A005:V002"
