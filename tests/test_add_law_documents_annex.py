"""add_law_documents: 고시 쪽 형식 판별·메타, 법령 별표 부모 청크."""
from src.data_chunking import add_law_documents as ALD


def test_pages_notice_meta_strips_notice_prefix():
    data = {"document": {"title": "식품등의 표시기준", "notice_number": "고시 제2025-60호",
                         "published_date": "2025-08-29", "effective_date": "2025-08-29"},
            "pages": [{"page": 1, "lines": ["제1조"]}]}
    assert ALD.is_pages_notice(data)
    assert ALD.law_meta(data) == {"title": "식품등의 표시기준", "version": "제2025-60호",
                                  "promulgated": "2025-08-29", "effective": "2025-08-29"}


def test_law_api_json_is_not_pages_notice():
    assert not ALD.is_pages_notice({"법령": {}})
    assert not ALD.is_pages_notice({"document": {"title": "x"}, "pages": []})


def test_annex_parents_keep_order_and_number():
    data = {"법령": {"별표": {"별표단위": [
        {"별표번호": "0001", "별표제목": "[별표 1] 첫째", "별표내용": [["가", "나"]]},
        {"별표번호": "0006", "별표제목": "[별표 6] 여섯째", "별표내용": ["3. 표시", "가. 내용"]},
    ]}}}
    rows = ALD.annex_parents(data, "doc", "data/x.json")
    assert [r["chunk_id"] for r in rows] == ["doc:B001", "doc:B002"]
    assert [r["source_span"] for r in rows] == ["별표 1", "별표 6"]
    assert rows[0]["chunk_type"] == "appendix"
    assert rows[1]["text"] == "[별표 6] 여섯째\n3. 표시\n가. 내용"
    assert rows[0]["text"] == "[별표 1] 첫째\n가\n나"


def test_annex_parents_empty_without_annexes():
    assert ALD.annex_parents({"법령": {}}, "doc", "x") == []
