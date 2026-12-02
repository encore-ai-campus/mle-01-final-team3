"""Legal recall from ad copy, without turning hypotheses into decisions."""
import pytest


@pytest.mark.parametrize("text", [
    "면역력 강화, 피로회복",
    "이 일반식품은 건강기능식품처럼 기능성이 있습니다.",
    "건강기능식품 인증 제품처럼 보이는 도안과 문구입니다.",
    "혈당 관리에 도움을 줍니다.",
])
def test_non_hff_functional_claim_generates_legal_hypothesis(text):
    from src.retrieval.legal_query_expansion import legal_queries
    queries = legal_queries(text, "GENERAL_FOOD")
    assert any(q.rule == "functional_food_confusion" for q in queries)
    assert all(q.text != text for q in queries)


def test_ingredient_effect_query_precedes_broader_functionality():
    from src.retrieval.legal_query_expansion import legal_queries
    queries = legal_queries("홍삼 원재료의 효능이 이 제품의 피로회복 효과입니다.", "GENERAL_FOOD")
    assert queries[0].rule == "ingredient_effect_confusion"
    assert "원재료" in queries[0].text and "오인" in queries[0].text
    assert len(queries) <= 2


@pytest.mark.parametrize("text,category", [
    ("달콤하고 부드러운 꿀입니다.", "GENERAL_FOOD"),
    ("zxqv 9381", "GENERAL_FOOD"),
    ("면역력 증진에 도움을 줄 수 있음", "HEALTH_FUNCTIONAL_FOOD"),
])
def test_no_blanket_expansion_without_relevant_claim(text, category):
    from src.retrieval.legal_query_expansion import legal_queries
    assert legal_queries(text, category) == []


def test_disease_claim_also_expands_for_hff():
    from src.retrieval.legal_query_expansion import legal_queries
    assert any(q.rule == "disease_claim" for q in legal_queries("치매 예방", "HEALTH_FUNCTIONAL_FOOD"))


@pytest.mark.parametrize("text,rule", [
    ("면류에 보존료 무첨가라고 표시", "additive_absence"),
    ("무보존료 제품", "additive_absence"),
    ("국내 최초 개발, 고객만족도 1위 제품", "comparison_superiority"),
])
def test_new_claim_types_generate_bounded_legal_hypotheses(text, rule):
    from src.retrieval.legal_query_expansion import legal_queries
    queries = legal_queries(text, "GENERAL_FOOD")
    assert [q.rule for q in queries] == [rule]
    assert len(queries) <= 2


@pytest.mark.parametrize("text", [
    "고객만족도 1위", "국내 최초 개발", "업계 최초",
])
def test_comparison_rule_matches_first_and_number_one(text):
    from src.retrieval.legal_query_expansion import legal_queries
    assert [q.rule for q in legal_queries(text, "GENERAL_FOOD")] == ["comparison_superiority"]


@pytest.mark.parametrize("text", [
    "최고급 원료로 만든 최고의 맛", "유일한 맛집 레시피", "넘버원 간식",
    "판매량 3위 안에 드는 제품", "위 제품은 2위", "판매 11위",
])
def test_comparison_rule_stays_within_agreed_scope(text):
    from src.retrieval.legal_query_expansion import legal_queries
    assert legal_queries(text, "GENERAL_FOOD") == []


def test_existing_hypotheses_keep_priority_when_new_rules_match():
    from src.retrieval.legal_query_expansion import legal_queries
    queries = legal_queries("원재료 효능으로 암 치료, 국내 최초 보존료 무첨가", "GENERAL_FOOD")
    assert [q.rule for q in queries] == ["ingredient_effect_confusion", "disease_claim"]
