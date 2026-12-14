"""law_pdf_parser: 법령 PDF 텍스트 줄 → 조·항·호·목 구조 → 기존 규칙의 청크 ID."""
from src.data_chunking import law_pdf_parser as LP
from src.data_extraction import normalization as N

LINES = [
    "테스트법",
    "[시행 2026. 10. 8.] [법률 제21525호, 2026. 4. 7., 타법개정]",
    "제1장 총칙",
    "제1조(목적)",                     # 목차 줄(내용 없음) — 본문 시작이 아니다
    "제2조(정의)",
    "제1장 총칙",
    "제1조(목적) 이 법은 테스트를 목적으로 한다. <개정 2022. 6. 10.>",
    "제2조(정의) 이 법에서 사용하는 용어의 뜻은 다음과 같다. <개정 2011. 6. 7., 2013. 5. 22.,",
    "2016. 2. 3.>",                    # 날짜가 줄 첫머리 — 호가 아니다
    "1. “식품”이란 모든 음식물을 말한다.",
    "2. “기구”란 다음 각 목의 어느 하나에 해당하는 것으로서 식품에 직접 닿는",
    "물건을 말한다.",
    "가. 음식을 먹을 때 사용하는 것",
    "나. 식품을 저장할 때 사용하는 것",
    "2의2. “공유주방”이란 여러 영업자가 함께 쓰는 장소를 말한다.",
    "3. 삭제<2018. 3. 13.>",
    "제2조(정의) 이 법에서 사용하는 용어의 뜻은 다음과 같다. <개정 2026. 9. 15.>",
    "1. 시행예정 판의 정의",
    "[시행일: 2026. 12. 31.] 제2조",
    "제3조 삭제 <2018. 3. 13.>",
    "제4조(준수사항) ① 영업자는 다음 각 호의 사항을 지켜야 한다.",
    "1. 첫째 사항",
    "7. 이 줄은 6호가 없으므로 호가 아니다",
    "2. 둘째 사항",
    "② 제1항에 따른 사항은",
    "제5항에 따라 정한다.",
    "[본조신설 2020. 1. 1.]",
    "제4조의2(특례) 특례를 둔다.",
    "부칙 <제1호,2020. 1. 1.>",
    "제1조(시행일) 이 법은 공포한 날부터 시행한다.",
]


def parsed():
    return LP.parse_lines("테스트법", [(1, ln) for ln in LINES[1:]])


def test_header_and_body_range():
    d = parsed()["document"]
    assert (d["title"], d["notice_number"], d["effective_date"]) == ("테스트법", "법률 제21525호", "2026-10-08")
    arts = [(a["article"], a["branch"]) for a in parsed()["articles"]]
    assert arts == [(1, None), (2, None), (3, None), (4, None), (4, 2)]   # 목차·부칙 제외


def test_future_version_dropped_current_kept():
    p = parsed()
    art2 = next(a for a in p["articles"] if a["article"] == 2)
    assert "2016. 2. 3.>" in art2["text"]                       # 날짜 줄은 이어진 본문
    assert [(i["item"], i["branch"]) for i in art2["items"]] == [(1, None), (2, None), (2, 2), (3, None)]
    assert p["document"]["excluded_future_versions"] == [
        {"target": "제2조", "effective": "2026-12-31", "action": "dropped_future_version"}]


def test_paragraph_on_heading_line_and_sequence_guard():
    art4 = next(a for a in parsed()["articles"] if (a["article"], a["branch"]) == (4, None))
    assert art4["text"] == "제4조(준수사항)"
    p1, p2 = art4["paragraphs"]
    assert [i["item"] for i in p1["items"]] == [1, 2]
    assert "7. 이 줄은" in p1["items"][0]["text"]               # 번호가 이어지지 않으면 본문
    assert p2["text"].endswith("제5항에 따라 정한다.")
    assert art4["annotations"] == ["[본조신설 2020. 1. 1.]"]


def test_chunk_ids_follow_existing_convention():
    rows = {r["chunk_id"]: r for r in LP.chunks(parsed(), "D", "data/x.json")}
    assert rows["D:A002:I002:M002"]["subitem"] == 2
    assert rows["D:A002:I002:V002"]["item"] == 2                 # 2의2 → I002:V002
    assert rows["D:A002:I002:V002"]["source_span"] == "제2조 제2의2호"
    assert rows["D:A004:P001:I002"]["paragraph"] == 1
    assert rows["D:A004:S002"]["text"].startswith("제4조의2(특례)")
    assert rows["D:A004:S002"]["article_sub"] == 2
    assert rows["D:A003"]["text"] == "제3조 삭제 <2018. 3. 13.>"
    assert rows["D:A002:I001"]["parent_id"] == "D:A002"          # 항 없이 바로 호


def test_subitem_letter_matches_numeric_index_key():
    assert N.subitem_number("가") == 1 and N.subitem_number("아") == 8 and N.subitem_number(3) == 3
    cited = N.citation_key({"law_name": "식품위생법", "law_name_trusted": True,
                            "article": 21, "item": 7, "subitem": "가"})
    indexed = N.citation_key({"law_name": "식품위생법", "law_name_trusted": True,
                              "article": 21, "item": 7, "subitem": 1})
    assert cited == indexed == "식품위생법|21|||7|1"


# ---- 처분 인용 판독 규칙 ----
from src.data_extraction import legal_parser as L  # noqa: E402
from src.data_extraction import structured_mapper as SM  # noqa: E402


def _cits(text):
    return [(c["law_name"], c["article"], c["paragraph"], c["item"], c["subitem"]) for c in L.parse_citations(text)]


def test_window_stops_at_next_reference():
    # '및 이 규칙 별표 1 제5호'의 5호는 법 제4조제1항의 호가 아니다
    assert _cits("다) 법 제4조제1항 및 이 규칙 별표 1 제5호(「축산물 위생관리법 시행령」 제21조제7호가목)") == [
        ("법", 4, 1, None, None), ("축산물 위생관리법 시행령", 21, None, 7, "가")]
    # 조 제목 괄호 뒤의 항은 읽는다
    assert _cits("식품위생법 제7조(식품 또는 식품첨가물에 관한 기준 및 규격) 4항") == [("식품위생법", 7, 4, None, None)]
    # 별표의 호·목은 조에 붙이지 않는다
    assert _cits("「식품위생법」 제44조제1항 및 같은법 시행규칙[별표17] 제7호카목에의하면") == [("식품위생법", 44, 1, None, None)]


def test_annex_related_article_takes_law_name_before_annex():
    assert _cits("축산물 위생관리법 시행규칙 [별표11] 행정처분 기준(제41조 및 제43조 관련)")[0][:2] == (
        "축산물 위생관리법 시행규칙", 41)


def test_subitem_regex_ignores_common_words():
    assert _cits("식품위생법 제31조 1항 자가품질검사 전항목 미실시(3품목)")[0][4] is None
    assert _cits("제21조제7호가목")[0][4] == "가"


def test_law_name_does_not_cross_lettered_annex_item():
    text = ("4) 「수입식품안전관리 특별법」 제5조, 제15조 및 제20조\n"
            "나. 건강기능식품의 경우 인정하지 않은 기능성\n"
            "다. 제2조 각 호의 사항을 표시ㆍ광고할 때 사실과 다른 내용")
    assert _cits(text) == [("수입식품안전관리 특별법", 5, None, None, None),
                           ("수입식품안전관리 특별법", 15, None, None, None),
                           ("수입식품안전관리 특별법", 20, None, None, None),
                           (None, 2, None, None, None)]


def test_record_law_field_is_context_for_bare_law_reference():
    chunk = {"document_id": "e25157ee2a78cbf1", "chunk_id": "e25157ee2a78cbf1:T9", "chunk_type": "case",
             "original_fields": {"DSPSDTLS_SEQ": "11", "LCNS_NO": "1",
                                 "LAWORD_CD_NM": "식품 등의 표시·광고에 관한 법률 ",
                                 "VILTCN": "(20251111)다) 법 제4조제1항 및 이 규칙 별표 1 제5호를 위반하여 표시하지 않은 경우"}}
    ea = next(e for e in SM.extract(chunk)["entities"] if e["entity_type"] == "EnforcementAction")
    assert ea["attributes"]["cited_provision_refs"] == "식품 등의 표시·광고에 관한 법률|4||1||"
    assert ea["attributes"]["cited_provision_resolutions"] == "resolved"
    assert ea["attributes"]["cited_provision_law_sources"] == "inherited"
