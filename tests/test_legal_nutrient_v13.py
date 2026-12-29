from src.retrieval.legal_nutrient_v13 import EXCEPTION_RULE, nutrient_queries_v13
from src.retrieval.legal_query_expansion import LegalQuery
from src.retrieval.search_evidence import LEGAL_STRATEGIES, strategy_version


def _rules(queries):
    return [q.rule for q in queries]


def test_unchanged_without_nutrient_claim():
    queries = [LegalQuery("factual_content", "a"), LegalQuery("exaggerated_quality", "b")]
    assert nutrient_queries_v13(queries, False) == queries


def test_drops_factual_content_and_adds_exception():
    queries = [LegalQuery("factual_content", "a"), LegalQuery("exaggerated_quality", "b")]
    assert _rules(nutrient_queries_v13(queries, True)) == [EXCEPTION_RULE, "exaggerated_quality"]


def test_exception_goes_after_disease_rules_and_within_limit():
    queries = [LegalQuery("disease_prevention", "p"), LegalQuery("factual_content", "a"),
               LegalQuery("comparison_target", "c"), LegalQuery("exaggerated_quality", "b")]
    assert _rules(nutrient_queries_v13(queries, True)) == ["disease_prevention", EXCEPTION_RULE, "comparison_target"]


def test_existing_exception_is_not_duplicated():
    queries = [LegalQuery(EXCEPTION_RULE, "e"), LegalQuery("factual_content", "a")]
    assert _rules(nutrient_queries_v13(queries, True)) == [EXCEPTION_RULE]


def test_strategy_registered_and_default_unchanged(monkeypatch):
    monkeypatch.setattr("src.retrieval.search_evidence.EVIDENCE_NOTES", False)  # 맨 뒤에 붙는 옵션 표시를 빼고 본다
    assert "guarded_v13" in LEGAL_STRATEGIES
    assert strategy_version("guarded_v13").endswith("ad-copy-legal-v13-nutrient-claim")
    assert "v13" not in strategy_version("guarded_v8")
