from types import SimpleNamespace

import pytest

from src.retrieval.legal_recall_v16 import herbal_match, herbal_names, medical_queries_v16
from src.retrieval.search_evidence import EvidenceSearchService, strategy_version

TABLE = "doc:B001"
CHUNKS = [
    {"chunk_id": TABLE, "document_id": "doc", "chunk_type": "table",
     "text": "한약의 처방명 및 이와 유사 명칭 [별표 1] 한약의 처방명 및 이와 유사명칭"},
    {"chunk_id": f"{TABLE}:R002", "document_id": "doc", "chunk_type": "table",
     "text": "가. ┌──┬──┐ │한약처방명 │한약처방명과 유사명칭 │"},
    {"chunk_id": f"{TABLE}:R003", "document_id": "doc", "chunk_type": "table",
     "text": "├──┼──┤ │공진(신)단 │공심환, 공보환 │"},
    {"chunk_id": f"{TABLE}:R012", "document_id": "doc", "chunk_type": "table",
     "text": "├──┼──┤ │총명탕 │총명전, 총명차, │ │ │총기원, 더총명 │"},
    {"chunk_id": f"{TABLE}:R037", "document_id": "doc", "chunk_type": "table",
     "text": "├──┼──┤ │기타 │성장환, 신기원 │"},
    # 같은 고시의 다른 표는 읽지 않는다
    {"chunk_id": "doc:B002:R002", "document_id": "doc", "chunk_type": "table",
     "text": "├──┼──┤ │세척 │물을 이용하여 불순물 제거 │"},
]


def rules(text, category="GENERAL_FOOD", herbal=None):
    return [q.rule for q in medical_queries_v16(text, category, [], herbal)]


def test_herbal_names_without_whole_table_chunk():
    """운영 색인(noparent)에는 표 전체 청크가 없고 제목은 첫 행 청크에 있다."""
    rows = [{"chunk_id": f"{TABLE}:R001", "document_id": "doc", "chunk_type": "table",
             "text": "[별표 1] 한약의 처방명 및 이와 유사명칭 한약의 처방명과 유사한 명칭은 다음 각 호와 같다."},
            *CHUNKS[1:]]
    assert herbal_names(rows) == herbal_names(CHUNKS)


def test_herbal_names_read_only_the_prescription_table():
    names = herbal_names(CHUNKS)
    assert names["공진단"] == names["공신단"] == f"{TABLE}:R003"
    assert names["총기원"] == f"{TABLE}:R012"
    assert "기타" not in names and "한약처방명" not in names
    assert not any("불순물" in name or name == "세척" for name in names)


@pytest.mark.parametrize("text, expected", [
    ("상품명: 총명탕 / 식품 분말", "R012"),
    ("공진단이라는 이름의 과자", "R003"),
    ("아이 성장환경을 생각한 쌀과자", None),  # '성장환'이 다른 말로 이어지면 이름이 아니다
    ("부드러운 감자즙 100ml", None),
])
def test_herbal_match_uses_name_boundary(text, expected):
    got = herbal_match(text, herbal_names(CHUNKS))
    assert (got.rsplit(":", 1)[1] if got else None) == expected


@pytest.mark.parametrize("text, rule", [
    ("수족구병으로 아픈 입안의 통증을 낮춰요.", "disease_symptom_relief"),
    ("비염으로 막힌 코를 뚫어 주는 유자 음료", "disease_symptom_relief"),
    ("건선으로 생긴 가려움 완화", "disease_symptom_relief"),
    ("편두통의 머리 아픔이 더는 반복되지 않는 젤리", "disease_symptom_relief"),
    ("위궤양 솔루션 두유", "disease_related_name"),
    ("'역류성 식도염 케어' 고형차", "disease_related_name"),
    ("이 음료는 식품이 아닙니다. 의약품입니다.", "medicine_identity"),
])
def test_new_rules_fire(text, rule):
    assert rule in rules(text)


@pytest.mark.parametrize("text", [
    "부드러운 감자즙 100ml",
    "이 음료는 의약품이 아닙니다.",
    "비염 증상을 줄여 주지 않습니다. 일반 식품입니다.",
    "통째로 갈아 만든 전통 식혜",
    "당을 줄인 고소한 두유",
])
def test_new_rules_stay_off_for_plain_copy(text):
    assert rules(text, herbal=herbal_names(CHUNKS)) == []


def test_symptom_relief_not_duplicated_when_symptom_stop_fires():
    fired = rules("위염으로 인한 복통이 싹 사라지는 매실 음료")
    assert "symptom_stop" in fired and "disease_symptom_relief" not in fired


def test_herbal_rule_puts_item_2ga_query_first():
    assert rules("총명탕 분말 30포", "HEALTH_FUNCTIONAL_FOOD", herbal_names(CHUNKS))[0] == "herbal_name"


def test_replace_broader_swaps_act_item_for_specific_row_only_in_v16():
    """통풍 사례: 기존 결과 5칸이 모두 판정 행이면 v14는 좁은 가설의 1-다 목 행을 넣지 못한다."""
    from src.retrieval.search_evidence import reserve_judgment_hits

    codes = {"R004": {"1-나"}, "R025": {"5-나"}, "R002": {"1-가", "1-나", "1-다", "1-라"},
             "R011": {"2-라"}, "I001": {"1-가", "1-나", "1-다", "1-라"}, "R005": {"1-다"}}
    level = {"R002": 1, "I001": 0}
    hit = lambda cid: SimpleNamespace(chunk_id=cid)
    original = [hit(c) for c in ("R004", "R025", "R002", "R011", "I001")]
    kwargs = dict(k=5, slots=3, codes_for_hit=lambda h: codes[h.chunk_id],
                  specificity_for_hit=lambda h: level.get(h.chunk_id, 2), specific_first_ids={"R005"})
    import src.retrieval.search_evidence as module
    module_is_judgment = module.is_judgment_search_candidate
    module.is_judgment_search_candidate = lambda _cid: True
    try:
        old, _ = reserve_judgment_hits(original, [hit("R005")], **kwargs)
        new, reserved = reserve_judgment_hits(original, [hit("R005")], replace_broader=True, **kwargs)
    finally:
        module.is_judgment_search_candidate = module_is_judgment
    assert "R005" not in [h.chunk_id for h in old]
    assert [h.chunk_id for h in new] == ["R005", "R004", "R025", "R002", "R011"]  # 법 호(I001)가 빠짐


def test_guarded_v16_attaches_matched_herbal_row(monkeypatch):
    service = EvidenceSearchService(legal_strategy="guarded_v16")
    bundle = SimpleNamespace(herbal=herbal_names(CHUNKS))
    parsed = SimpleNamespace(claim=SimpleNamespace(text="총명탕 | 분말형 30포"), requestId="t")
    monkeypatch.setattr(service, "_structural_hit",
                        lambda _b, _p, chunk_id, rank: SimpleNamespace(chunk_id=chunk_id, rank=rank))
    out = service._attach_herbal_name(bundle, parsed, [SimpleNamespace(chunk_id="x")])
    assert [hit.chunk_id for hit in out] == ["x", f"{TABLE}:R012"]
    assert service._attach_herbal_name(bundle, parsed, out) == out  # 이미 있으면 그대로
    assert "v16" in strategy_version("guarded_v16")
