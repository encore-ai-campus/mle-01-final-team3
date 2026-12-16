"""고시형 원료 기능성 표(notice_ingredients) 테스트. 공전 청크 모양을 흉내 낸 작은 입력으로 확인한다."""
from __future__ import annotations

from src.retrieval.notice_ingredients import ALIASES, build_notice_table, match_notice

_PATH = "data/data_parsing/01_건강기능식품/법령_고시/현재/기준규격/제2026-43호/건강기능식품의 기준 및 규격_(제1~제3)_개정.json"
_TEST_PATH = _PATH.replace("(제1~제3)_개정", "(제4)")


def _chunk(section: int, text: str, path: str = _PATH) -> dict:
    return {"chunk_id": f"doc:PG001:S{section:04d}", "document_id": "doc", "source_path": path, "text": text}


def _table():
    return build_notice_table([
        _chunk(1, "1-14 비타민 C"),
        _chunk(2, "1) 제조기준 (1) 원재료 : 비타민 C"),
        _chunk(3, "3) 제품의 요건 (1) 기능성 내용 (가) 결합조직 형성과 기능유지에 필요 (나) 철의 흡수에 필요 "
                  "(2) 일일섭취량 : 30 ~ 1,000 mg"),
        _chunk(4, "1-17 철"),
        _chunk(5, "3) 제품의 요건 (1) 기능성 내용 (가) 체내 산소운반과 혈액생성에 필요 (2) 일일섭취량 : 3.6 ~ 15 mg"),
        _chunk(6, "1-18 아연"),
        _chunk(7, "3) 제품의 요건 (1) 기능성 내용 (가) 정상적인 면역기능에 필요 (나) 정상적인 세포분열에 필요 "
                  "(2) 일일섭취량 : 2.55 ~ 12 mg"),
        _chunk(8, "2-1 인삼"),
        _chunk(9, "3) 최종제품의 요건 (1) 기능성 내용 (가) 면역력 증진·피로개선에 도움을 줄 수 있음 "
                  "(나) 간 건강에 도움을 줄 수 있음[1) (2) (다)의 제조방법에 한함] (2) 일일섭취량 : 3 ~ 80 mg"),
        _chunk(10, "2-7 <삭 제>"),
        _chunk(11, "2-9 코엔자임Q10"),
        _chunk(12, "3) 최종제품의 요건"),  # 쪽이 바뀌며 제목만 남은 청크
        _chunk(13, "(1) 기능성 내용 : 항산화 ･ 높은 혈압 감소에 도움을 줄 수 있음 (2) 일일섭취량 : 90~100 mg"),
        _chunk(14, "2-26 마리골드꽃추출물"),
        _chunk(15, "3) 최종제품의 요건 (1) 기능성 내용 : 노화로 인해 감소될 수 있는 황반색소밀도를 유지하여 "
                   "눈 건강에 도움을 줄 수 있음 (2) 일일섭취량 : 루테인으로서 10 ~ 20 mg"),
        _chunk(16, "2-99 시험용 원료", _TEST_PATH),  # 시험법 문서는 읽지 않는다
        _chunk(17, "3) 제품의 요건 (1) 기능성 내용 : 쓰면 안 됨", _TEST_PATH),
    ])


def test_table_reads_functions_and_conditions():
    table = _table()
    assert set(table) == {"1-14", "1-17", "1-18", "2-1", "2-9", "2-26"}
    assert [f.text for f in table["1-18"].functions] == ["정상적인 면역기능에 필요", "정상적인 세포분열에 필요"]
    ginseng = {f.text: f.conditional for f in table["2-1"].functions}
    assert ginseng == {"면역력 증진·피로개선에 도움을 줄 수 있음": False, "간 건강에 도움을 줄 수 있음": True}
    assert table["2-9"].chunk_id == "doc:PG001:S0013"
    assert table["1-14"].keys == ("비타민C",)


def test_ingredients_are_narrowed_to_the_one_named_in_the_ad():
    table = _table()
    both = match_notice(table, ["비타민C", "아연"], "면역플러스", "환절기에도 든든하게 면역플러스")
    assert [i.number for i in both.items] == ["1-14", "1-18"]
    only_zinc = match_notice(table, ["비타민C", "아연"], "면역플러스", "아연이 피부를 매끈하게")
    assert [i.number for i in only_zinc.items] == ["1-18"]
    assert only_zinc.firm == ("정상적인 면역기능에 필요", "정상적인 세포분열에 필요")
    assert only_zinc.chunk_ids == ("doc:PG001:S0007",)


def test_conditional_functions_are_kept_apart():
    found = match_notice(_table(), ["홍삼농축액", "인삼"], None, "간 건강을 확실하게")
    assert found.firm == ("면역력 증진·피로개선에 도움을 줄 수 있음",)
    assert found.conditional == ("간 건강에 도움을 줄 수 있음",)


def test_title_and_ad_are_searched_strictly_only_without_ingredients():
    table = _table()
    assert [i.number for i in match_notice(table, [], "루테인 아이핏", "눈이 편해지는").items] == ["2-26"]
    assert match_notice(table, [], "멀티비타 구미", "면역력이 확실하게") is None  # 줄인 말은 찾지 않는다
    assert match_notice(table, [], "철저한 관리", "철저히 만든 겨울철 간식") is None  # 한 글자 이름은 제목·문구에서 안 찾는다
    assert match_notice(table, ["녹용"], "루테인 아이핏", "눈") is None  # 주원료가 있는데 못 찾으면 추측하지 않는다
    assert [i.number for i in match_notice(table, ["철"], None, "x").items] == ["1-17"]  # 주원료 칸의 한 글자 이름은 정확히 같을 때


def test_aliases_point_at_fixed_notice_items():
    # 사람이 넣는 별칭은 공전 항목 번호로 고정한다(공전 개정으로 번호가 바뀌면 여기서 드러난다)
    assert ALIASES["루테인"] == ("2-26",)
    assert ALIASES["가르시니아"] == ("2-25",)
    assert ALIASES["비타민B군"] == ("1-6", "1-7", "1-8", "1-9", "1-10", "1-11", "1-12", "1-13")
    assert ALIASES["오메가3"] == ALIASES["오메가-3"] == ("2-16",)
    assert ALIASES["코엔자임Q10"] == ALIASES["코큐텐"] == ("2-9",)
    assert ALIASES["NAG"] == ("2-31",) and ALIASES["MSM"] == ("2-55",)
    assert ALIASES["유산균"] == ("2-51",) and ALIASES["프로폴리스"] == ("2-8",)
