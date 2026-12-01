"""split_law_annexes: 법령 별표 → 부모 + 행 청크, 별표 호·목 표시."""
from src.data_chunking import chunk_store as CS
from src.data_chunking import split_law_annexes as SA

ANNEX = {"별표번호": "0001", "별표제목": "부당한 표시 또는 광고의 내용",
         "별표내용": [["■ 시행령 [별표 1]", "", "  부당한 표시 또는 광고의 내용",
                      "  1. 질병의 예방ㆍ치료에 효능이 있는 것으로 인식할 우려가 있는 다음 각 목의 표",
                      "  시 또는 광고",
                      "    가. 질병 발생을 예방한다는 내용",
                      "       1) 특수의료용도식품의 경우는 제외",
                      "    나. 질병 치료 효과가 있다는 내용",
                      "  2. 의약품으로 인식할 우려가 있는 표시",
                      "    다. 순서가 맞지 않는 목",
                      "  비고",
                      "  1. 비고의 번호는 호가 아니다"]]}
PARENT = {"document_id": "D", "chunk_id": "D:B001", "parent_id": None, "chunk_type": "appendix",
          "text": "부당한 표시 또는 광고의 내용\n...", "source_path": "x.json", "source_id": "D",
          "source_chunk_id": "D:B001", "source_page": None, "source_span": "별표 1",
          "article": None, "paragraph": None, "item": None, "subitem": None, "table_role": "parent"}


def rows():
    return SA.annex_rows(PARENT, ANNEX)


def test_rows_split_at_item_and_subitem_and_keep_all_lines():
    rs = rows()
    assert [r["chunk_id"] for r in rs][:2] == ["D:B001:R001", "D:B001:R002"]
    lines = [ln.strip() for r in rs for ln in r["text"].splitlines() if ln.strip()]
    assert lines == [ln.strip() for ln in SA.annex_lines(ANNEX) if ln.strip()]
    assert all(r["parent_id"] == "D:B001" and r["table_role"] == "row" and r["annex_no"] == 1 for r in rs)


def test_labels_follow_order_and_stop_at_note():
    labels = [(r.get("annex_item"), r.get("annex_subitem"), r["text"].strip()[:4]) for r in rs_()]
    assert ("1", "가", "가. 질") in labels and ("1", "나", "나. 질") in labels
    assert ("2", None, "2. 의") in labels
    assert (None, None, "다. 순") in labels            # 2호 아래 첫 목이 '다' → 순서가 안 맞아 표시하지 않음
    assert (None, None, "1. 비") in labels             # 비고의 번호


def rs_():
    return rows()


def test_wrapped_line_and_deeper_level_stay_in_row():
    first_item = next(r for r in rows() if r.get("annex_item") == "1" and not r.get("annex_subitem"))
    assert first_item["text"].splitlines()[-1].strip() == "시 또는 광고"
    sub_ga = next(r for r in rows() if r.get("annex_subitem") == "가")
    assert "1) 특수의료용도식품" in sub_ga["text"]


def test_long_annex_rows_are_capped():
    big = {"별표번호": "0002", "별표제목": "t", "별표내용": [["x" * 200] * 30]}
    rs = SA.annex_rows(dict(PARENT, chunk_id="D:B002"), big)
    assert max(len(r["text"]) for r in rs) <= SA.MAX_ROW_CHARS


def test_duplicate_document_dropped_and_parents_skipped_in_retrieval(monkeypatch):
    dup = dict(PARENT, document_id="df71ee26b065bf5b", chunk_id="df71ee26b065bf5b:A001", chunk_type="article")
    other = dict(PARENT, chunk_id="D:A001", chunk_type="article", table_role=None)
    out, stats = SA.build([dup, other])
    assert stats["duplicate_chunks_removed"] == 1 and out == [other]
    monkeypatch.setattr(CS, "iter_chunks", lambda **kw: iter([PARENT, dict(PARENT, chunk_id="D:B001:R001",
                                                                          table_role="row")]))
    assert [r["chunk_id"] for r in CS.iter_retrieval_chunks()] == ["D:B001:R001"]
