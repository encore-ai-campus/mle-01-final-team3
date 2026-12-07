"""guarded_v9 선택 단계: 제품 전용 문서 순서, 예외 행 교체 보호, 기준규격 항목 제목 붙이기."""
from dataclasses import dataclass

import pytest

from src.retrieval.legal_selection_v9 import (
    attach_item_heading, item_headings, preserve_exception_keep_top, prioritize_scoped,
)

HFF = "HEALTH_FUNCTIONAL_FOOD"
STANDARD = "data/data_parsing/01_건강기능식품/법령_고시/현재/기준규격/제2026-43호/건강기능식품의 기준 및 규격_(제1~제3)_개정.json"
HFF_RULE = "data/data_parsing/law/건강기능식품에 관한 법률 시행규칙.json"
DECREE = "data/data_parsing/law/식품 등의 표시ㆍ광고에 관한 법률 시행령.json"
OTHER_LAW = "data/data_parsing/law/농림축산식품부 소관 친환경농어업 육성 및 유기식품 등의 관리ㆍ지원에 관한 법률 시행규칙.json"


@dataclass
class Hit:
    chunk_id: str
    source_path: str
    rank: int = 0


def ids(hits):
    return [h.chunk_id for h in hits]


def test_prioritize_puts_scoped_documents_by_search_rank_before_common_rest():
    hits = [Hit("o:B001:R099", OTHER_LAW, 5), Hit("h:B029:R018", HFF_RULE, 4),
            Hit("s:PG080:S0353", STANDARD, 1), Hit("426e03491e10c123:B001:R003", DECREE, 9)]
    assert ids(prioritize_scoped(hits, HFF)) == [
        "426e03491e10c123:B001:R003", "s:PG080:S0353", "h:B029:R018", "o:B001:R099"]


def test_prioritize_keeps_v8_order_for_general_food_and_unknown_category():
    hits = [Hit("o:B001:R099", OTHER_LAW, 5), Hit("s:PG080:S0353", STANDARD, 1)]
    # 일반식품: 건강기능식품 전용 문서는 적용 불가로 뒤에 (v8 prioritize와 같음)
    assert ids(prioritize_scoped(hits, "GENERAL_FOOD")) == ["o:B001:R099", "s:PG080:S0353"]
    # 분류 미상: 전용 문서를 앞당기지 않고 들어온 순서 유지
    assert ids(prioritize_scoped(hits, None)) == ["o:B001:R099", "s:PG080:S0353"]


def codes(table):
    return lambda hit: table.get(hit.chunk_id, [])


def test_exception_keeps_top_scoped_hit_and_replaces_lower_one():
    selected = [Hit("a:R003", DECREE), Hit("s:S0353", STANDARD), Hit("s:S0825", STANDARD)]
    exception = [Hit("a:R013", DECREE)]
    out = preserve_exception_keep_top(selected, exception, codes({"a:R003": ["1-가"]}))
    assert ids(out) == ["a:R003", "s:S0353", "a:R013"]


def test_exception_not_added_when_only_codes_or_top_scoped_could_be_replaced():
    selected = [Hit("a:R003", DECREE), Hit("s:S0353", STANDARD)]
    out = preserve_exception_keep_top(selected, [Hit("a:R013", DECREE)], codes({"a:R003": ["1-가"]}))
    assert ids(out) == ids(selected)


def test_exception_replaces_common_hit_like_v8_when_no_scoped_hit():
    selected = [Hit("a:R003", DECREE), Hit("o:R099", OTHER_LAW)]
    out = preserve_exception_keep_top(selected, [Hit("a:R013", DECREE)], codes({"a:R003": ["1-가"]}))
    assert ids(out) == ["a:R003", "a:R013"]


def chunk(cid, text, path=STANDARD):
    return {"chunk_id": cid, "document_id": cid.split(":")[0], "text": text, "source_path": path}


@pytest.fixture
def headings():
    return item_headings([
        chunk("s:PG079:S0349", "4) 시험법 ... - 79 -"),
        chunk("s:PG080:S0350", "1-12 비타민 B\n12"),
        chunk("s:PG080:S0351", "1) 제조기준\n(1) 원료"),
        chunk("s:PG080:S0353", "3) 제품의 요건\n(1) 기능성 내용 : 정상적인 엽산 대사에 필요"),
        chunk("s:PG081:S0355", "1-13 비오틴"),
        chunk("s:PG081:S0358", "3) 제품의 요건"),
        chunk("x:PG001:S0002", "본문", path="data/data_parsing/law/x.json"),  # 기준규격 아님
    ])


def test_item_headings_follow_latest_heading_in_document(headings):
    assert headings == {"s:PG080:S0351": "s:PG080:S0350", "s:PG080:S0353": "s:PG080:S0350",
                        "s:PG081:S0358": "s:PG081:S0355"}


def test_attach_heading_once_for_first_standard_hit(headings):
    selected = [Hit("a:R003", DECREE), Hit("s:PG080:S0353", STANDARD), Hit("s:PG081:S0358", STANDARD)]
    made = []
    out = attach_item_heading(selected, headings, lambda cid, rank: made.append((cid, rank)) or Hit(cid, STANDARD, rank))
    assert ids(out) == ["a:R003", "s:PG080:S0353", "s:PG081:S0358", "s:PG080:S0350"]
    assert made == [("s:PG080:S0350", 4)]


def test_attach_heading_skips_present_or_rejected(headings):
    present = [Hit("s:PG080:S0353", STANDARD), Hit("s:PG080:S0350", STANDARD)]
    assert attach_item_heading(present, headings, lambda cid, rank: pytest.fail("이미 있음")) == present
    selected = [Hit("s:PG080:S0353", STANDARD)]
    assert attach_item_heading(selected, headings, lambda cid, rank: None) == selected
    assert attach_item_heading([Hit("a:R003", DECREE)], headings, lambda cid, rank: pytest.fail("대상 없음"))
