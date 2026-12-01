from datetime import date

import pytest

from src.retrieval import document_status as DS


@pytest.mark.parametrize("meta,day,want", [
    ({"effective_from": "2026-12-01", "validity_verified": True}, "2026-11-30", "SCHEDULED"),
    ({"effective_from": "2026-12-01", "validity_verified": True}, "2026-12-01", "IN_FORCE"),
    ({"effective_from": "2020-01-01", "effective_to": "2026-12-01", "validity_verified": True}, "2026-12-01", "EXPIRED"),
    ({"effective_from": "2020-01-01", "effective_to": "2026-12-01", "validity_verified": True}, "2026-11-30", "IN_FORCE"),
    ({"effective_from": "2020-01-01", "validity_verified": False}, "2026-12-01", "UNKNOWN"),
    ({}, "2026-12-01", "UNKNOWN"),
])
def test_temporal_boundaries_and_unknown(meta, day, want):
    assert DS.temporal_status(meta, day) == want


def test_path_marker_does_not_hide_api_date_or_invent_validity():
    row = DS.classify("d", "data/data_parsing/01/법령_고시/현재/x.json", date(2026, 12, 1),
                      meta={"시행일자": "20280101"})
    assert row["effective_from"] == "2028-01-01"
    assert DS.temporal_status(row, "2026-12-01") == "SCHEDULED"
    unknown = DS.classify("u", "data/data_parsing/law/x.json", date(2026, 12, 1), meta={})
    assert unknown["effective_from"] == ""
    assert DS.temporal_status(unknown, "2026-12-01") == "UNKNOWN"


def test_unverified_legacy_status_csv_cannot_drive_date_policy(tmp_path):
    path = tmp_path / "old.csv"
    path.write_text("document_id,status\na,current\n", encoding="utf-8")
    with pytest.raises(ValueError, match="effective_from"):
        DS.load_temporal_metadata(path)


def test_shared_candidates_and_validation():
    from src.retrieval.bm25_retriever import candidate_indices

    chunks = [{"chunk_id": f"{d}:1", "document_id": d, "chunk_type": "item",
               "source_path": "data/data_parsing/law/x.json"} for d in ("now", "old", "next", "unknown")]
    metadata = {
        "now": {"effective_from": "2020-01-01", "validity_verified": True},
        "old": {"effective_to": "2026-12-01"},
        "next": {"effective_from": "2028-01-01"},
    }
    kw = {"temporal_metadata": metadata, "as_of_date": "2026-12-01"}
    assert candidate_indices(chunks, {}, "law", date_policy="IN_FORCE", **kw) == [0, 3]
    assert candidate_indices(chunks, {}, "law", date_policy="FUTURE_PRECHECK", **kw) == [0, 2, 3]
    with pytest.raises(ValueError):
        candidate_indices(chunks, {}, "all", True, date_policy="IN_FORCE", **kw)
    with pytest.raises(ValueError):
        candidate_indices(chunks, {}, "all", as_of_date="2026-12-01")
    with pytest.raises(ValueError, match="UNSUPPORTED_FILTER"):
        candidate_indices(chunks, {}, "all", filters={"productCategory": "GENERAL_FOOD"})
    with pytest.raises(ValueError):
        candidate_indices(chunks, {}, "all", date_policy="IN_FORCE", **(kw | {"as_of_date": "2026-02-30"}))
    assert candidate_indices(chunks, {}, "all", filters={"chunkTypes": ["guide"]}) == []
