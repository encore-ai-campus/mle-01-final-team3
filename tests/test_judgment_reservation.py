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


ANNEX = "426e03491e10c123:B001:R"
LAW_I003 = "7d237411cc7cb62e:A008:P001:I003"


def annex_hit(row, text):
    h = hit(f"{ANNEX}{row}")
    h.text = text
    return h


def test_specificity_levels():
    from src.retrieval.search_evidence import citation_specificity
    assert citation_specificity(hit(LAW_I003)) == 0
    assert citation_specificity(annex_hit("012", "3. 건강기능식품이 아닌 것을")) == 1
    assert citation_specificity(annex_hit("031", "아. 「건강기능식품에 관한 법률」")) == 2


def _reserve(original, judgment, codes):
    from src.retrieval.search_evidence import citation_specificity
    return reserve_judgment_hits(original, judgment, k=5, slots=3,
                                 codes_for_hit=lambda h: codes[h.chunk_id],
                                 specificity_for_hit=citation_specificity)


def test_annex_row_is_reserved_even_when_law_item_covers_its_code():
    law, r012 = hit(LAW_I003), annex_hit("012", "3. 건강기능식품이 아닌 것을")
    original = [law, *(hit(c) for c in "abcd")]
    codes = {LAW_I003: ["3"], r012.chunk_id: ["3"], **{c: [] for c in "abcd"}}
    selected, reserved = _reserve(original, [r012], codes)
    assert reserved == [r012.chunk_id]
    assert [h.chunk_id for h in selected] == [r012.chunk_id, LAW_I003, "a", "b", "c"]


def test_subitem_is_reserved_even_when_item_header_covers_its_code():
    header = annex_hit("023", "5. 소비자를 기만하는 표시 또는 광고")
    r031 = annex_hit("031", "아. 「건강기능식품에 관한 법률」")
    original = [header, *(hit(c) for c in "abcd")]
    codes = {header.chunk_id: ["5-가", "5-아"], r031.chunk_id: ["5-아"], **{c: [] for c in "abcd"}}
    _, reserved = _reserve(original, [r031], codes)
    assert reserved == [r031.chunk_id]


def test_less_specific_hit_is_skipped_when_annex_row_already_covers_it():
    r012 = annex_hit("012", "3. 건강기능식품이 아닌 것을")
    law = hit(LAW_I003)
    original = [r012, *(hit(c) for c in "abcd")]
    codes = {LAW_I003: ["3"], r012.chunk_id: ["3"], **{c: [] for c in "abcd"}}
    _, reserved = _reserve(original, [law], codes)
    assert reserved == []


def test_same_specificity_with_same_code_is_still_skipped():
    r040, r041 = annex_hit("040", "가. 판매 사례품"), annex_hit("041", "나. 미풍양속")
    original = [r040, *(hit(c) for c in "abcd")]
    codes = {r040.chunk_id: ["8"], r041.chunk_id: ["8"], **{c: [] for c in "abcd"}}
    _, reserved = _reserve(original, [r041], codes)
    assert reserved == []


def test_specific_row_does_not_consume_slot_needed_for_new_violation_code():
    r007 = annex_hit("007", "2. 질병 예방 및 치료에 효능이 있는 내용")
    r002 = annex_hit("002", "1. 거짓ㆍ과장된 내용")
    r011 = annex_hit("011", "라. 의약품의 효능을 증대한다는 내용")
    law = hit(LAW_I003)
    original = [hit(c) for c in "abcde"]
    codes = {r007.chunk_id: ["2-가", "2-라"], r002.chunk_id: ["1-가"],
             r011.chunk_id: ["2-라"], LAW_I003: ["3"], **{c: [] for c in "abcde"}}

    selected, reserved = _reserve(original, [r007, r002, r011, law], codes)

    assert LAW_I003 in reserved
    assert "3" in {code for h in selected for code in codes[h.chunk_id]}


def test_specific_row_replaces_less_specific_reservation_without_losing_codes():
    r007 = annex_hit("007", "2. 질병 예방 및 치료에 효능이 있는 내용")
    r002 = annex_hit("002", "1. 거짓ㆍ과장된 내용")
    law = hit(LAW_I003)
    r012 = annex_hit("012", "3. 건강기능식품이 아닌 것을 건강기능식품으로")
    original = [hit(c) for c in "abcde"]
    codes = {r007.chunk_id: ["2-가"], r002.chunk_id: ["1-가"],
             LAW_I003: ["3"], r012.chunk_id: ["3"], **{c: [] for c in "abcde"}}

    selected, reserved = _reserve(original, [r007, r002, law, r012], codes)

    assert reserved == [r007.chunk_id, r002.chunk_id, r012.chunk_id]
    assert {code for h in selected for code in codes[h.chunk_id]} == {"1-가", "2-가", "3"}


def test_narrow_head_subitem_is_reserved_although_item_header_covers_its_code():
    """별표 1 "1." 머리 행이 1-가~1-라를 덮어도, 좁은 가설이 찾은 가목 행은 새 근거로 예약한다."""
    from src.retrieval.search_evidence import citation_specificity
    header = annex_hit("002", "1. 질병의 예방ㆍ치료에 효능이 있는 것으로 인식할 우려가 있는")
    r003 = annex_hit("003", "가. 질병 또는 질병군(疾病群)의 발생을 예방한다는 내용의 표시ㆍ광고")
    noise = [annex_hit(row, "가. 다른 호") for row in ("030", "031", "032")]
    original = [header, *(hit(c) for c in "abcd")]
    codes = {header.chunk_id: ["1-가", "1-나", "1-다", "1-라"], r003.chunk_id: ["1-가"],
             **{h.chunk_id: [h.chunk_id[-3:]] for h in noise}, **{c: [] for c in "abcd"}}
    judgment = [r003, *noise]
    args = dict(k=5, slots=3, codes_for_hit=lambda h: codes[h.chunk_id],
                specificity_for_hit=citation_specificity)

    _, before = reserve_judgment_hits(original, judgment, **args)
    selected, after = reserve_judgment_hits(original, judgment, **args,
                                            specific_first_ids={r003.chunk_id})

    assert r003.chunk_id not in before
    assert after[0] == r003.chunk_id
    assert header.chunk_id in [h.chunk_id for h in selected]
