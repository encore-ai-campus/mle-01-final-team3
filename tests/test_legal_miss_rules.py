"""놓친 조항 보완 옵션(SEARCH_SINGLE_INGREDIENT, SEARCH_MEDICINE_INCLUSION). 문구는 테스트용으로 만든 예시다."""
import threading
from types import SimpleNamespace

import pytest

from src.retrieval.legal_miss_rules import (
    ANNEX1_R009, ANNEX1_R020, UNUSED_ADDITIVE_EXCEPTION, medicine_inclusion_claim, medicine_inclusion_enabled,
    mentions_preservative, missed_rows, preservative_exception_enabled, single_ingredient_enabled, single_ingredient_mismatch,
)

APPLE = ["사과", "비타민C(산화방지제)", "정제수"]


@pytest.mark.parametrize("text, ingredients", [
    ("방부제 없이 자연 그대로, 원재료는 오직 사과 한 가지", APPLE),
    ("재료는 단 하나, 도라지", ["도라지", "설탕"]),
    ("오직 국내산 도라지만 넣었습니다", ["도라지", "벌꿀"]),
    ("토마토 하나로 만든 주스", ["토마토", "설탕"]),
    ("흑마늘만으로 만든 진액", ["흑마늘농축액", "벌꿀"]),
    ("착즙 사과 100% 주스", ["사과농축액", "설탕"]),
])
def test_single_ingredient_mismatch_fires(text, ingredients):
    assert single_ingredient_mismatch(text, ingredients)


@pytest.mark.parametrize("text, ingredients", [
    ("원재료는 오직 사과 한 가지", ["사과"]),                       # 사실이다
    ("원재료는 오직 사과 한 가지", ["사과", "정제수"]),              # 물은 세지 않는다
    ("원재료는 오직 사과 한 가지", ["사과", "사과농축액"]),           # 같은 원재료
    ("원재료는 오직 사과 한 가지", []),                             # 비교할 목록이 없다
    ("착즙 사과 100% 주스", APPLE),                                # 100%는 첨가물만 더 든 경우 켜지 않는다
    ("국내산 100% 사과즙과 벌꿀", ["배", "벌꿀"]),
    ("원재료 하나하나 꼼꼼히 골랐습니다", APPLE),
    ("재료는 하나부터 열까지 직접 손질합니다", APPLE),
    ("신선한 사과만 골라 담은 주스", APPLE),
    ("사과 한 가지 맛만 고집하지 않습니다", APPLE),
    ("하루 한 포만으로 간편하게", APPLE),
])
def test_single_ingredient_mismatch_stays_off(text, ingredients):
    assert not single_ingredient_mismatch(text, ingredients)


@pytest.mark.parametrize("text", [
    "일반의약품 등급으로 만든 프리미엄 홍삼 젤리", "의약품급 원료를 담은 도라지청",
    "한약재로 달인 생약 제제, 흑마늘 진액", "한방 제제로 나온 쌍화 음료", "이 젤리는 의약품에 속합니다",
])
def test_medicine_inclusion_fires(text):
    assert medicine_inclusion_claim(text)


@pytest.mark.parametrize("text", [
    "본 제품은 의약품이 아닙니다", "의약품에 해당하지 않습니다", "의약품 등급 시설에서 위생적으로 제조",
    "의약품급 품질관리로 만들었습니다", "한약재 향을 살린 차", "유산균 제제 연구", "최고 등급 홍삼 젤리",
])
def test_medicine_inclusion_stays_off(text):
    assert not medicine_inclusion_claim(text)


@pytest.mark.parametrize("name, enabled", [
    ("SEARCH_SINGLE_INGREDIENT", single_ingredient_enabled),
    ("SEARCH_MEDICINE_INCLUSION", medicine_inclusion_enabled),
])
def test_options_are_on_by_default_and_can_be_turned_off(name, enabled):
    assert enabled({})
    for value in ("", "on", " ON ", "1", "true"):
        assert enabled({name: value}), value
    for value in ("off", " OFF ", "0", "false", "no"):
        assert not enabled({name: value}), value


def test_missed_rows_follow_each_option():
    text = "생약 제제, 원재료는 오직 사과 한 가지"
    assert missed_rows(text, APPLE, single_ingredient=False, medicine_inclusion=False) == []
    assert missed_rows(text, APPLE, single_ingredient=True, medicine_inclusion=False) == [ANNEX1_R020]
    assert missed_rows(text, APPLE, single_ingredient=False, medicine_inclusion=True) == [ANNEX1_R009]
    assert missed_rows(text, APPLE, single_ingredient=True, medicine_inclusion=True) == [ANNEX1_R009, ANNEX1_R020]


def test_strategy_version_records_options(monkeypatch):
    from src.retrieval import search_evidence as module
    monkeypatch.setattr(module, "EVIDENCE_NOTES", False)  # 맨 뒤에 붙는 다른 옵션의 표시가 섞이지 않게 끈다
    monkeypatch.setattr(module, "SINGLE_INGREDIENT", False)
    monkeypatch.setattr(module, "MEDICINE_INCLUSION", False)
    monkeypatch.setattr(module, "PRESERVATIVE_EXCEPTION", False)
    base = module.strategy_version("guarded_v17_llm")
    plain = module.strategy_version("guarded_v17")
    monkeypatch.setattr(module, "SINGLE_INGREDIENT", True)
    monkeypatch.setattr(module, "MEDICINE_INCLUSION", True)
    assert module.strategy_version("guarded_v17_llm") == base + "+single-ingredient-v1+medicine-inclusion-v1"
    assert module.strategy_version("guarded_v17") == plain


def test_search_appends_row_after_existing_results(monkeypatch):
    """기존 근거의 내용과 순서는 그대로 두고 맨 뒤에 한 행만 붙인다."""
    from src.retrieval import search_evidence as module
    from src.retrieval.bm25_retriever import SearchHit

    rows = [SearchHit(rank, 1.0 / rank, f"426e03491e10c123:B001:{name}", "law", "law", name, "law.json", None, name)
            for rank, name in enumerate(("R038", "R025", "R006", "R033", "R035", "R020"), 1)]

    class Retriever:
        def search(self, _query, **options):
            return rows if options.get("allowed_chunk_ids") else rows[:5]

    service = module.EvidenceSearchService.__new__(module.EvidenceSearchService)
    service.legal_strategy, service.noise_filter = "guarded_v18", frozenset()
    service._recognized_functions = lambda _parsed: []
    service._notice_functions = lambda _bundle, _parsed: None
    service._product_conflict = lambda _hit, _parsed: False
    service._annex1_codes, service.graph = {}, None
    service._derived_ranking = lambda *_args, **_kwargs: []
    bundle = SimpleNamespace(retriever=Retriever(), encoder_lock=threading.RLock(),
                             judgment_ids={row.chunk_id for row in rows}, nutrients={}, herbal={}, item_headings={})
    text = "원재료는 오직 사과 한 가지"
    parsed = SimpleNamespace(topK={"LEGAL_PROVISION": 5}, asOfDate="2026-12-23", datePolicy="IN_FORCE", filters={},
                             requestId="test", claim=SimpleNamespace(text=text),
                             product=SimpleNamespace(productCategory="GENERAL_FOOD", mainIngredients=APPLE, title=""))
    monkeypatch.setattr(module, "SINGLE_INGREDIENT", False)
    before = [row.chunk_id for row in service._search_target(bundle, parsed, "LEGAL_PROVISION", text)]
    monkeypatch.setattr(module, "SINGLE_INGREDIENT", True)
    after = [row.chunk_id for row in service._search_target(bundle, parsed, "LEGAL_PROVISION", text)]
    assert before and ANNEX1_R020 not in before
    assert after == [*before, ANNEX1_R020]


# ---- 보존료 예외 조항 (SEARCH_PRESERVATIVE_EXCEPTION, 기본 꺼짐) --------------------------------------
def test_preservative_exception_is_off_by_default():
    assert not preservative_exception_enabled({})
    for value in ("", "off", "0", "아무거나"):
        assert not preservative_exception_enabled({"SEARCH_PRESERVATIVE_EXCEPTION": value}), value
    for value in ("on", "1", "TRUE", " yes "):
        assert preservative_exception_enabled({"SEARCH_PRESERVATIVE_EXCEPTION": value}), value


@pytest.mark.parametrize("text, expected", [
    ("보존료를 넣지 않은 살구잼", True),
    ("방 부 제 없는 간장", True),
    ("Preservative-Free 머스터드", True),
    ("안식향산나트륨 무첨가 음료", True),
    ("색소를 넣지 않은 살구잼", False),
    ("오래 보존하려면 냉장 보관하세요", False),
    ("", False),
])
def test_mentions_preservative(text, expected):
    assert mentions_preservative(text) is expected


def test_strategy_version_records_preservative_exception(monkeypatch):
    from src.retrieval import search_evidence as module
    monkeypatch.setattr(module, "EVIDENCE_NOTES", False)
    monkeypatch.setattr(module, "PRESERVATIVE_EXCEPTION", False)
    base, plain = module.strategy_version("guarded_v17_llm"), module.strategy_version("guarded_v17")
    monkeypatch.setattr(module, "PRESERVATIVE_EXCEPTION", True)
    assert module.strategy_version("guarded_v17_llm") == base + "+preservative-exception-v1"
    assert module.strategy_version("guarded_v17") == plain


@pytest.mark.parametrize("text, attached", [("보존료를 넣지 않은 살구잼", True), ("새콤달콤한 살구잼", False)])
def test_search_appends_preservative_exception(monkeypatch, text, attached):
    """기존 근거와 순서는 그대로 두고, 보존료를 말한 광고에만 예외 조항 하나를 맨 뒤에 붙인다."""
    from src.retrieval import search_evidence as module
    from src.retrieval.bm25_retriever import SearchHit

    rows = [SearchHit(rank, 1.0 / rank, f"426e03491e10c123:B001:{name}", "law", "law", name, "law.json", None, name)
            for rank, name in enumerate(("R038", "R025", "R006", "R033", "R035", "R020"), 1)]

    class Retriever:
        def search(self, _query, **options):
            return rows if options.get("allowed_chunk_ids") else rows[:5]

    service = module.EvidenceSearchService.__new__(module.EvidenceSearchService)
    service.legal_strategy, service.noise_filter = "guarded_v18", frozenset()
    service._recognized_functions = lambda _parsed: []
    service._notice_functions = lambda _bundle, _parsed: None
    service._product_conflict = lambda _hit, _parsed: False
    service._annex1_codes, service.graph = {}, None
    service._derived_ranking = lambda *_args, **_kwargs: []
    bundle = SimpleNamespace(retriever=Retriever(), encoder_lock=threading.RLock(),
                             judgment_ids={row.chunk_id for row in rows}, nutrients={}, herbal={}, item_headings={})
    found = SearchHit(9, 0.0, UNUSED_ADDITIVE_EXCEPTION, "law", "law", "I005", "law.json", None, "I005")
    service._structural_hit = lambda _bundle, _parsed, chunk_id, _rank: (
        found if chunk_id == UNUSED_ADDITIVE_EXCEPTION else None)
    parsed = SimpleNamespace(topK={"LEGAL_PROVISION": 5}, asOfDate="2026-12-31", datePolicy="IN_FORCE", filters={},
                             requestId="test", claim=SimpleNamespace(text=text),
                             product=SimpleNamespace(productCategory="GENERAL_FOOD", mainIngredients=[], title=""))
    monkeypatch.setattr(module, "PRESERVATIVE_EXCEPTION", False)
    before = [row.chunk_id for row in service._search_target(bundle, parsed, "LEGAL_PROVISION", text)]
    monkeypatch.setattr(module, "PRESERVATIVE_EXCEPTION", True)
    after = [row.chunk_id for row in service._search_target(bundle, parsed, "LEGAL_PROVISION", text)]
    assert before and UNUSED_ADDITIVE_EXCEPTION not in before
    assert after == before + ([UNUSED_ADDITIVE_EXCEPTION] if attached else [])
