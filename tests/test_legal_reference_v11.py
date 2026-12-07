"""guarded_v11 인용 조항 선택: 시행령 제2조 호를 광고 문구 낱말로 고른다."""
from src.retrieval.legal_reference_v11 import ARTICLE2, select_cited_item

ITEMS = frozenset(f"{ARTICLE2}:I00{n}" for n in range(1, 6))


def test_dates_go_to_item2_and_default_item1():
    assert select_cited_item("제조일로부터 12개월까지 드실 수 있습니다.", ITEMS) == f"{ARTICLE2}:I002"
    assert select_cited_item("소비기한 24개월로 넉넉한 참기름", ITEMS) == f"{ARTICLE2}:I002"
    assert select_cited_item("양배추 착즙액 80 mL가 들어 있습니다.", ITEMS) == f"{ARTICLE2}:I001"
    assert select_cited_item("HACCP 인증을 받은 두부", ITEMS) == f"{ARTICLE2}:I001"  # 제5호(축산물 인증)는 고르지 않음


def test_gmo_and_traceability():
    assert select_cited_item("Non-GMO 콩으로 만든 두부", ITEMS) == f"{ARTICLE2}:I003"
    assert select_cited_item("이력추적관리 등록 제품", ITEMS) == f"{ARTICLE2}:I004"


def test_other_citations_and_missing_item_return_none():
    assert select_cited_item("아무 문구", frozenset({"x:A014:I001"})) is None
    assert select_cited_item("제조일로부터 1년까지", frozenset({f"{ARTICLE2}:I001"})) is None
