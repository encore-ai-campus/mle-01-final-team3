from src.retrieval.bm25_retriever import SearchHit
from src.retrieval.search_evidence import reserve_judgment_hits, usable_codes_for_hit
import pytest


def hit(cid):
    return SearchHit(1, 1.0, cid, "item", "법령", "별표 1", "data/data_parsing/law/x.json", None, cid)


def test_reserved_hits_are_unique_and_preserve_original_order():
    original = [hit(cid) for cid in ("a", "b", "c", "d", "e")]
    judgment = [hit(cid) for cid in ("b", "x", "y", "z")]
    codes = {"a": ["A"], "b": ["B"], "c": [], "d": [], "e": [],
             "x": ["X"], "y": ["Y"], "z": ["Z"]}
    selected, reserved = reserve_judgment_hits(original, judgment, k=5, slots=2,
                                                codes_for_hit=lambda h: codes[h.chunk_id])
    assert [h.chunk_id for h in selected] == ["x", "y", "a", "b", "c"]
    assert reserved == ["x", "y"]


def test_unused_reservation_falls_back_to_original_hits():
    selected, reserved = reserve_judgment_hits([hit("a"), hit("b"), hit("c")],
                                               [hit("a")], k=3, slots=2,
                                               codes_for_hit=lambda h: [h.chunk_id])
    assert [h.chunk_id for h in selected] == ["a", "b", "c"]
    assert reserved == []


def test_unique_original_codes_cannot_be_displaced():
    original = [hit(cid) for cid in ("a", "b", "c", "d", "e")]
    selected, reserved = reserve_judgment_hits(original, [hit("x")], k=5, slots=3,
                                               codes_for_hit=lambda h: [h.chunk_id])
    assert [h.chunk_id for h in selected] == ["a", "b", "c", "d", "e"]
    assert reserved == []


def test_scheduled_hit_does_not_reserve_a_usable_code():
    scheduled = hit("future")
    scheduled.temporal_status = "SCHEDULED"
    assert usable_codes_for_hit(scheduled, {"future": ["A"]}) == []


@pytest.mark.parametrize("protected_codes", [[], ["A"]])
def test_existing_annex_row_is_kept_and_new_reserved_hits_lead(protected_codes):
    annex = "426e03491e10c123:B001:R999"
    original = [hit(cid) for cid in ("a", "b", "c", annex, "d")]
    judgment = [hit(cid) for cid in ("x", "y", "z")]
    codes = {"a": ["A"], "b": [], "c": [], annex: protected_codes,
             "d": [], "x": ["X"], "y": ["Y"], "z": ["Z"]}
    selected, reserved = reserve_judgment_hits(original, judgment, k=5, slots=3,
                                                codes_for_hit=lambda h: codes[h.chunk_id])
    assert reserved == ["x", "y", "z"]
    assert [h.chunk_id for h in selected] == ["x", "y", "z", "a", annex]
