from src.retrieval.legal_recall_v14 import hff_term_claim, medical_queries_v14

GF, KIDS, HFF = "GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD", "HEALTH_FUNCTIONAL_FOOD"


def rules(text, category=GF):
    return [q.rule for q in medical_queries_v14(text, category, [])]


def test_rules_fire_on_medical_claims():
    assert "symptom_stop" in rules("감기 기침 싹 멎는 도라지 캔디 50g")
    assert "symptom_stop" in rules("이 건강기능식품은 비염의 재채기를 멈춰 줍니다.", HFF)
    assert "disease_related_name" in rules("위염닥터 감자스낵 3봉")
    assert "disease_related_name" in rules("신장염 진단을 받았다면 골라 보세요.")
    assert "drug_potentiation" in rules("혈압약의 약효를 2배 높입니다.", HFF)
    assert "drug_substitute" in rules("해열제 대신 포도맛 음료", KIDS)
    assert "drug_substitute" in rules("복용하던 감기약은 이 제품으로 대신하세요.")
    assert "medicine_sale" in rules("정제 30개입, 의약품으로 판매합니다.", HFF)
    assert "disease_avoid" in rules("장염에 걸리지 않도록, 냉장 보리차 6병")
    assert "disease_cure" in rules("아토피 피부염을 낫게 하는 두유")
    assert "competitor_insult" in rules("경쟁사 과자는 먹을 가치도 없는 쓰레기!", KIDS)
    assert "hff_term" in rules("제품 유형: 건강기능식품 | 발효 음료 500ml")


def test_negated_notices_do_not_fire():
    assert rules("이 제품은 처방약을 대신하지 않습니다.") == []
    assert rules("감기약의 효과를 높이는 제품이 아닙니다.") == []
    assert rules("이 제품은 건강기능식품이 아닙니다.") == []
    assert rules("고소한 검은콩 두유 1L") == []


def test_hff_term_only_for_non_hff_products():
    assert hff_term_claim("건강기능식품 과일맛 젤리", KIDS)
    assert not hff_term_claim("건강기능식품 홍삼 스틱", HFF)
    assert not hff_term_claim("이 제품은 건강기능식품이 아닙니다", GF)


def test_new_rule_replaces_broad_v8_rule():
    from src.retrieval.legal_query_expansion import LegalQuery
    base = [LegalQuery("medicine_confusion", "q"), LegalQuery("exaggerated_quality", "q")]
    got = [q.rule for q in medical_queries_v14("해열제 대신 마시세요", GF, base)]
    assert got == ["drug_substitute", "exaggerated_quality"]
