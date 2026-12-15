from types import SimpleNamespace

from src.retrieval.legal_standard_v12 import (
    is_test_method, match_nutrient, nutrient_exception_target, nutrient_requirements, prioritize_scoped_v12,
)

_STD = "data/data_parsing/01_건강기능식품/법령_고시/현재/기준규격/x/건강기능식품의 기준 및 규격_(제1~제3)_개정.json"
_TEST = "data/data_parsing/01_건강기능식품/법령_고시/현재/기준규격/x/건강기능식품의 기준 및 규격_(제4).json"


def _chunk(section, text, path=_STD):
    return {"chunk_id": f"std:PG001:S{section:04d}", "source_path": path, "text": text}


CHUNKS = [
    _chunk(1, "1-6 비타민 B\n1"), _chunk(2, "3) 제품의 요건\n(1) 기능성 내용 : 탄수화물과 에너지 대사에 필요"),
    _chunk(3, "1-12 비타민 B12"), _chunk(4, "1) 제조기준"), _chunk(5, "3) 제품의 요건\n(1) 기능성 내용 : 엽산 대사"),
    _chunk(6, "1-17 철"), _chunk(7, "3) 제품의 요건\n(1) 기능성 내용 : 혈액생성"),
    _chunk(8, "1-20 셀레늄(또는 셀렌)"), _chunk(9, "3) 제품의 요건\n(1) 기능성 내용 : 유해산소"),
    _chunk(10, "2-1 인삼"), _chunk(11, "3) 제품의 요건\n(1) 기능성 내용 : 면역력"),
]


def test_nutrient_table_reads_section1_requirements_and_aliases():
    table = nutrient_requirements(CHUNKS)
    assert table == {"비타민B1": "std:PG001:S0002", "비타민B12": "std:PG001:S0005", "철": "std:PG001:S0007",
                     "셀레늄": "std:PG001:S0009", "셀렌": "std:PG001:S0009"}  # 2-1 기능성 원료는 제외


def test_match_prefers_longer_name_and_word_boundaries():
    table = nutrient_requirements(CHUNKS)
    assert match_nutrient("비타민 B12는 엽산 대사에 필요", table) == "std:PG001:S0005"
    assert match_nutrient("비타민 B1은 에너지에 필요", table) == "std:PG001:S0002"
    assert match_nutrient("철분은 혈액 생성에 필요", table) == "std:PG001:S0007"
    assert match_nutrient("철저한 관리로 건강 유지에 도움", table) is None


def test_exception_target_only_for_non_health_functional_food_with_function_claim():
    table = nutrient_requirements(CHUNKS)
    text = "셀렌은 유해산소로부터 세포를 보호하는 데 필요"
    assert nutrient_exception_target(text, "GENERAL_FOOD", table) == "std:PG001:S0009"
    assert nutrient_exception_target(text, "HEALTH_FUNCTIONAL_FOOD", table) is None
    assert nutrient_exception_target(text, None, table) is None
    assert nutrient_exception_target("셀렌 50μg 함유", "GENERAL_FOOD", table) is None


def test_test_method_document_goes_after_standard_within_scoped_group():
    hit = lambda cid, path, rank: SimpleNamespace(chunk_id=cid, source_path=path, rank=rank)
    common = hit("law:A001", "data/data_parsing/law/식품 등의 표시ㆍ광고에 관한 법률 시행규칙.json", 1)
    test_doc = hit("t:PG001:S0001", _TEST, 2)
    standard = hit("std:PG001:S0002", _STD, 5)
    assert is_test_method(_TEST) and not is_test_method(_STD)
    ordered = prioritize_scoped_v12([common, test_doc, standard], "HEALTH_FUNCTIONAL_FOOD")
    assert [h.chunk_id for h in ordered] == ["std:PG001:S0002", "t:PG001:S0001", "law:A001"]


def test_preferred_nutrient_requirement_leads_scoped_group():
    hit = lambda cid, path, rank: SimpleNamespace(chunk_id=cid, source_path=path, rank=rank)
    other = hit("std:PG001:S0011", _STD, 1)
    wanted = hit("std:PG001:S0002", _STD, 13)
    ordered = prioritize_scoped_v12([other, wanted], "HEALTH_FUNCTIONAL_FOOD", preferred="std:PG001:S0002")
    assert [h.chunk_id for h in ordered] == ["std:PG001:S0002", "std:PG001:S0011"]


def test_match_allows_amount_right_after_name():
    table = nutrient_requirements(CHUNKS)
    assert match_nutrient("1회 제공량에 철 12 mg, 철은 혈액생성에 필요", table) == "std:PG001:S0007"
    assert match_nutrient("철은 혈액생성에 필요", table) == "std:PG001:S0007"
    assert match_nutrient("셀렌 55μg, 세포 보호에 필요", table) == "std:PG001:S0009"
    assert match_nutrient("겨울철 300g, 건강 유지에 도움", table) is None
    assert match_nutrient("비타민 B12 2.4㎍ 함유", table) == "std:PG001:S0005"
