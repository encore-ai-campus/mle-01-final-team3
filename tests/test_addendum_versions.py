"""부칙 청크의 판(어느 개정 고시의 부칙인지) 표시 (2026-12-22 결정)."""
from scripts import label_addendum_versions_20261222 as L

REG = {"source_path": "law/건강기능식품의+기준+및+규격+일부개정고시(제2026-43호,+2026.6.11.).json",
       "title": "건강기능식품의 기준 및 규격", "version": "제2026-43호"}
NO_REG = {"source_path": "", "title": ""}


def chunks(*texts):
    return [{"text": t} for t in texts]


def test_inline_header_sets_notice_and_date():
    versions, last = L.label_versions(chunks("조치를 하여야 한다.\n부칙 <제2023-58호, 2023.9.18.>",
                                             "제1조(시행일) 이 고시는 고시한 날부터 시행한다.",
                                             "제2조(경과조치) 종전의 규정에 따른다."), NO_REG)
    assert versions[0] is None
    assert versions[1] == {"notice": "제2023-58호", "date": "2023-09-18", "source": "부칙 머리글"}
    assert versions[2]["notice"] == "제2023-58호" and last == "제2023-58호"


def test_header_split_over_lines_by_ocr():
    versions, _ = L.label_versions(chunks("조치를\n부\n칙\n<제2024-23호\n2024\n6\n11>", "제1조시행일"), NO_REG)
    assert versions[1]["notice"] == "제2024-23호" and versions[1]["date"] == "2024-06-11"


def test_history_table_row_gives_version_to_bare_header():
    versions, _ = L.label_versions(chunks("46 ○ 고시 제2026-32호 ○ 키토올리고당의 기능성 내용 추가\n"
                                          "(2026. 4. 13.) ○ 개별성분별 시험법 개정\n부 칙",
                                          "제1조(시행일) 이 고시는 고시한 날부터 시행한다."), NO_REG)
    assert versions[1] == {"notice": "제2026-32호", "date": "2026-04-13", "source": "개정 이력 표", "row": 46}


def test_next_header_inside_chunk_keeps_chunk_in_previous_version():
    versions, last = L.label_versions(chunks(
        "46 ○ 고시 제2026-32호 ○ 내용\n(2026. 4. 13.)\n부 칙",
        "제3조(경과조치) 종전의 규정에 따른다.\n47 ○ 고시 제2026-43호 ○ 내용\n(2026. 6. 11.)\n부 칙",
        "제1조(시행일) 이 고시는 고시한 날부터 시행한다."), NO_REG)
    assert versions[1]["notice"] == "제2026-32호"
    assert versions[2]["notice"] == "제2026-43호" and versions[2]["date"] == "2026-06-11"
    assert last == "제2026-43호"


def test_bare_header_without_table_uses_document_title():
    versions, _ = L.label_versions(chunks("제 4. 3. 3-35를 삭제한다.\n부 칙", "제1조(시행일)"), REG)
    assert versions[1] == {"notice": "제2026-43호", "date": "2026-06-11", "source": "문서 제목"}


def test_relabel_puts_notice_in_label():
    assert L.relabel("부칙 제1조", "제2026-32호") == "부칙(제2026-32호) 제1조"
    assert L.relabel("부칙 <제2026-7호>", "제2026-7호") == "부칙(제2026-7호)"
    assert L.relabel(None, "제2026-7호") == "부칙(제2026-7호)"


def test_official_history_covers_hff_standard_current_notice():
    assert L.OFFICIAL_HISTORY["c6e1f86dbab0f4c7"]["제2026-43호"] == "2026-06-11"
    assert "제2004-14호" not in L.OFFICIAL_HISTORY["c6e1f86dbab0f4c7"]     # 연혁 목록에 없는 판
