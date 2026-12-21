"""SEARCH_NOISE_FILTER(관련성 낮은 법령 근거 거르기) 선택 옵션 테스트. 검색 색인·서버 없이 돈다."""
from types import SimpleNamespace

import pytest

from src.retrieval.noise_filter import (
    CATEGORY, ORGANIC, SINGLE_LIST, category_mismatch, noise_options, organic_unrelated, single_list,
)
from src.retrieval.search_evidence import EvidenceSearchService


def hit(chunk_id, components, title="식품 등의 표시ㆍ광고에 관한 법률 시행령"):
    return SimpleNamespace(chunk_id=chunk_id, components=components, document_title=title, rank=1, score=0.016)


def test_default_is_category_and_organic():
    assert noise_options({}) == {CATEGORY, ORGANIC}
    assert noise_options({"SEARCH_NOISE_FILTER": "  "}) == {CATEGORY, ORGANIC}


def test_off_disables_everything():
    assert noise_options({"SEARCH_NOISE_FILTER": "off"}) == frozenset()
    assert noise_options({"SEARCH_NOISE_FILTER": " OFF "}) == frozenset()


def test_options_are_parsed_case_insensitively():
    assert noise_options({"SEARCH_NOISE_FILTER": "Single_List, category"}) == {SINGLE_LIST, CATEGORY}


def test_unknown_option_is_rejected():
    with pytest.raises(ValueError):
        noise_options({"SEARCH_NOISE_FILTER": "single_list,typo"})


def test_single_list_means_only_one_of_bm25_or_dense():
    assert single_list(hit("a", {"bm25": {"rank": 2}}))
    assert single_list(hit("c", {"dense": {"rank": 1}}))
    assert not single_list(hit("b", {"bm25": {"rank": 1}, "dense": {"rank": 3}}))
    assert not single_list(hit("d", None))  # 순위 정보가 없는 후보(규칙·그래프)는 건드리지 않는다


def test_category_mismatch_only_for_general_food():
    title = "어린이 식생활안전관리 특별법 시행규칙"
    assert category_mismatch(title, "GENERAL_FOOD")
    assert category_mismatch("어린이 기호식품 품질인증 현황", "GENERAL_FOOD")
    assert not category_mismatch(title, "CHILDREN_PREFERRED_FOOD")
    assert not category_mismatch(title, "HEALTH_FUNCTIONAL_FOOD")
    assert not category_mismatch("식품 등의 표시ㆍ광고에 관한 법률", "GENERAL_FOOD")


ORGANIC_LAW = "농림축산식품부 소관 친환경농어업 육성 및 유기식품 등의 관리ㆍ지원에 관한 법률 시행규칙"


def test_organic_law_dropped_only_when_ad_does_not_mention_it():
    assert organic_unrelated(ORGANIC_LAW, "감기약과 함께 마시면 약효가 두 배로 빨라지는 배도라지즙")
    assert not organic_unrelated(ORGANIC_LAW, "유기 농 사과로 만든 주스")  # 띄어쓰기는 무시한다
    assert not organic_unrelated(ORGANIC_LAW, "ORGANIC 착즙 주스")
    assert not organic_unrelated(ORGANIC_LAW, "무농약 쌀로 지은 누룽지")
    assert not organic_unrelated("식품 등의 표시ㆍ광고에 관한 법률 시행령", "약효가 두 배")


def service_with(options):
    service = object.__new__(EvidenceSearchService)  # 색인을 올리지 않고 거르기 단계만 확인한다
    service.noise_filter = frozenset(options)
    return service


def run_drop(options, hits, category="GENERAL_FOOD", ad="매일 아침 이 차 한 잔이면 감기 걱정 없어요"):
    bundle = SimpleNamespace(registry={"kids": {"title": "어린이 식생활안전관리 특별법 시행규칙"},
                                       "eco": {"title": ORGANIC_LAW}})
    parsed = SimpleNamespace(product=SimpleNamespace(productCategory=category), claim=SimpleNamespace(text=ad))
    return [h.chunk_id for h in service_with(options)._drop_noise(hits, bundle, parsed)]


def test_drop_noise_single_list_keeps_hits_found_by_both():
    hits = [hit("law:A1", {"bm25": {}, "dense": {}}), hit("form:B20", {"bm25": {}}), hit("list:PG5", {"dense": {}})]
    assert run_drop({SINGLE_LIST}, hits) == ["law:A1"]


def test_drop_noise_category_uses_registry_title():
    hits = [hit("law:A1", {"bm25": {}, "dense": {}}), hit("kids:B20", {"bm25": {}, "dense": {}}, title="")]
    assert run_drop({CATEGORY}, hits) == ["law:A1"]
    assert run_drop({CATEGORY}, hits, category="CHILDREN_PREFERRED_FOOD") == ["law:A1", "kids:B20"]


def test_drop_noise_off_options_keep_everything():
    hits = [hit("form:B20", {"bm25": {}}), hit("kids:B20", {"bm25": {}, "dense": {}})]
    assert run_drop({CATEGORY}, hits[:1]) == ["form:B20"]
    assert run_drop({SINGLE_LIST}, hits[1:]) == ["kids:B20"]


def test_drop_noise_without_registry_uses_hit_title():
    parsed = SimpleNamespace(product=SimpleNamespace(productCategory="GENERAL_FOOD"),
                             claim=SimpleNamespace(text="바삭한 과자"))
    hits = [hit("law:A1", {}), hit("eco:B17", {}, title=ORGANIC_LAW)]
    kept = service_with({CATEGORY, ORGANIC})._drop_noise(hits, SimpleNamespace(), parsed)
    assert [h.chunk_id for h in kept] == ["law:A1"]


def test_drop_noise_organic_uses_ad_text():
    hits = [hit("law:A1", {"bm25": {}, "dense": {}}), hit("eco:B17", {"bm25": {}, "dense": {}}, title="")]
    assert run_drop({ORGANIC}, hits) == ["law:A1"]
    assert run_drop({ORGANIC}, hits, ad="유기농 녹차 한 잔") == ["law:A1", "eco:B17"]
    assert run_drop({CATEGORY}, hits) == ["law:A1", "eco:B17"]
