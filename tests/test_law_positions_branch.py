"""조의N 청크의 위치(source_span)와 부모가 같은 조의N을 가리키는지. ID는 바꾸지 않는다."""
from src.data_chunking.law_positions import normalize_positions


def _row(cid, kind, span, parent=None, text="", **loc):
    return {"document_id": "d", "chunk_id": cid, "chunk_type": kind, "source_span": span, "parent_id": parent,
            "text": text, "article": 20, **loc}


def _rows():
    return [
        _row("d:A020", "article", "제20조", text="제20조(교육계획 등)"),
        _row("d:A020:P001", "paragraph", "제20조 제1항", "d:A020", "① 교육계획을 …", paragraph=1),
        _row("d:A020:V003", "article", "제20조", text="제20조의3(기능성 불인정의 범위) 다음 각 호의 기능을 말한다."),
        # 원문에 ①이 없는 조라 항 청크가 없고, 호는 제20조 제1항 밑에 잘못 달려 있다
        _row("d:A020:P001:I002:V002", "item", "제20조 제1항 제2호", "d:A020:P001", "2. 성행위 시 지속 기능",
             paragraph=1, item=2),
        _row("d:A020:V004", "article", "제20조", text="제20조의4(재평가)"),
        _row("d:A020:P001:V004", "paragraph", "제20조 제1항", "d:A020:P001", "① 재평가는 …", paragraph=1),
        _row("d:A020:P001:I001:V003", "item", "제20조 제1항 제1호", "d:A020:P001", "1. …", paragraph=1, item=1),
        _row("d:A020:P001:I001:V003:M001", "subitem", "제20조 제1항 제1호 1목", "d:A020:P001:I002:V002", "가. …",
             paragraph=1, item=1, subitem=1),
    ]


def test_branch_is_added_to_span_and_parent_moves_to_same_branch():
    rows = _rows()
    out = {r["chunk_id"]: r for r in normalize_positions(rows)}
    assert [r["chunk_id"] for r in normalize_positions(rows)] == [r["chunk_id"] for r in rows]   # ID 그대로
    assert out["d:A020"]["source_span"] == "제20조" and out["d:A020:P001"]["source_span"] == "제20조 제1항"
    assert out["d:A020:V003"]["source_span"] == "제20조의3"
    # 항 청크가 없는 조의 호: 부모는 조문, 원문에 없는 '제1항'은 위치에서 뺀다
    assert out["d:A020:P001:I002:V002"]["source_span"] == "제20조의3 제2호"
    assert out["d:A020:P001:I002:V002"]["parent_id"] == "d:A020:V003"
    # 항이 있는 조의 항·호·목
    assert out["d:A020:P001:V004"]["source_span"] == "제20조의4 제1항"
    assert out["d:A020:P001:V004"]["parent_id"] == "d:A020:V004"
    assert out["d:A020:P001:I001:V003"]["source_span"] == "제20조의4 제1항 제1호"
    assert out["d:A020:P001:I001:V003"]["parent_id"] == "d:A020:P001:V004"
    assert out["d:A020:P001:I001:V003:M001"]["source_span"] == "제20조의4 제1항 제1호 1목"
    assert out["d:A020:P001:I001:V003:M001"]["parent_id"] == "d:A020:P001:I001:V003"


def test_correct_parent_and_existing_branch_span_are_left_alone():
    rows = [_row("d:A020:S003", "article", "제20조의3", text="제20조의3(기능성 불인정의 범위)"),
            _row("d:A020:S003:P001", "paragraph", "제20조의3 제1항", "d:A020:S003", "① …", paragraph=1)]
    out = {r["chunk_id"]: r for r in normalize_positions(rows)}
    assert out["d:A020:S003:P001"]["source_span"] == "제20조의3 제1항"
    assert out["d:A020:S003:P001"]["parent_id"] == "d:A020:S003"


def test_rerun_is_idempotent():
    once = list(normalize_positions(_rows()))
    assert list(normalize_positions(once)) == once


def test_single_chunk_call_fixes_span_without_context():
    """legal_parser.from_law_chunk 처럼 청크 하나만 넘겨도 article_sub가 있으면 위치를 고친다."""
    row = _row("d:A020:P001:I002:V002", "item", "제20조 제1항 제2호", "d:A020:P001", "2. …",
               paragraph=1, item=2, article_sub=3)
    out = next(normalize_positions([row]))
    assert out["source_span"] == "제20조의3 제1항 제2호" and out["parent_id"] == "d:A020:P001"
