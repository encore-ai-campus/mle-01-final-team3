"""SEARCH_EVIDENCE_NOTES(법령 근거에 상위 문장의 뜻을 적는 옵션) 테스트. 검색 색인·서버 없이 돈다."""
import pytest

import src.retrieval.search_evidence as search_evidence
from src.retrieval.evidence_notes import (
    FUNCTIONAL_EXCEPTION, FUNCTIONAL_SCOPE, UNFAIR_ITEM, UNUSED_EXCEPTION, evidence_notes, evidence_notes_enabled,
)

ANNEX1 = "426e03491e10c123:B001:"
NOTICE = "bc579008458506dd:A002:"


def test_notes_are_on_by_default_and_can_be_turned_off():
    assert evidence_notes_enabled({})
    for value in ("", "on", " ON "):
        assert evidence_notes_enabled({"SEARCH_EVIDENCE_NOTES": value}), value
    for value in ("off", " OFF ", "0", "false", "no"):
        assert not evidence_notes_enabled({"SEARCH_EVIDENCE_NOTES": value}), value


@pytest.mark.parametrize("row", ["R013", "R014", "R015", "R016"])
def test_functional_exception_rows_say_they_are_exceptions(row):
    assert evidence_notes(ANNEX1 + row) == [FUNCTIONAL_EXCEPTION]


@pytest.mark.parametrize("row", ["R012", "R017", "R034"])
def test_other_annex_rows_have_no_note(row):
    assert evidence_notes(ANNEX1 + row) == []


def test_unfair_notice_items_say_they_are_unfair():
    assert evidence_notes(NOTICE + "I003:M002") == [UNFAIR_ITEM]  # 보존료 무첨가 표시
    assert evidence_notes(NOTICE + "I004") == [UNFAIR_ITEM]


def test_unused_ingredient_items_are_exceptions():
    assert evidence_notes(NOTICE + "I005:M001") == [UNUSED_EXCEPTION]
    assert evidence_notes(NOTICE + "I005") == []  # 본문에 금지와 예외가 모두 적혀 있다


def test_functional_notice_names_its_scope_and_unknown_ids_are_ignored():
    assert evidence_notes("7d220f707bc9e05e:A004:P001:I001") == [FUNCTIONAL_SCOPE]
    assert evidence_notes("other:A001") == []
    assert evidence_notes(None) == []


def test_strategy_version_records_the_option(monkeypatch):
    monkeypatch.setattr(search_evidence, "EVIDENCE_NOTES", False)
    assert "evidence-notes" not in search_evidence.strategy_version("guarded_v17_llm")
    monkeypatch.setattr(search_evidence, "EVIDENCE_NOTES", True)
    assert search_evidence.strategy_version("guarded_v17_llm").endswith("+evidence-notes-v1")