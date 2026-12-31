import csv

import pytest

FIELDS = ["document_id", "title", "reason", "replacement_document_id", "decided_on", "basis"]
REGISTRY = {"broken": "깨진 고시", "clean": "깨끗한 고시", "other": "다른 고시"}


def _write(path, rows, fields=FIELDS):
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _row(**over):
    row = {"document_id": "broken", "title": "깨진 고시", "reason": "OCR 깨짐",
           "replacement_document_id": "clean", "decided_on": "2026-12-22", "basis": "진행기록 9절"}
    row.update(over)
    return row


def test_load_reads_rows_and_keeps_replacement(tmp_path):
    from src.retrieval.index_exclusions import load

    rows = load(_write(tmp_path / "x.csv", [_row()]), registry=REGISTRY)
    assert list(rows) == ["broken"]
    assert rows["broken"]["replacement_document_id"] == "clean"


def test_missing_file_excludes_nothing(tmp_path):
    from src.retrieval.index_exclusions import excluded_ids, load

    assert load(tmp_path / "none.csv", registry=REGISTRY) == {}
    assert excluded_ids(tmp_path / "none.csv") == frozenset()


@pytest.mark.parametrize("over, message", [
    ({"document_id": ""}, "document_id is required"),
    ({"reason": ""}, "reason is required"),
    ({"basis": ""}, "basis is required"),
    ({"replacement_document_id": ""}, "replacement_document_id is required"),
    ({"replacement_document_id": "broken"}, "must differ"),
    ({"document_id": "ghost"}, "not in document_registry"),
    ({"replacement_document_id": "ghost"}, "not in document_registry"),
])
def test_bad_rows_are_rejected(tmp_path, over, message):
    from src.retrieval.index_exclusions import load

    with pytest.raises(ValueError, match=message):
        load(_write(tmp_path / "x.csv", [_row(**over)]), registry=REGISTRY)


def test_duplicate_document_id_is_rejected(tmp_path):
    from src.retrieval.index_exclusions import load

    with pytest.raises(ValueError, match="duplicate document_id"):
        load(_write(tmp_path / "x.csv", [_row(), _row()]), registry=REGISTRY)


def test_missing_column_is_rejected(tmp_path):
    from src.retrieval.index_exclusions import load

    fields = [f for f in FIELDS if f != "basis"]
    row = {k: v for k, v in _row().items() if k != "basis"}
    with pytest.raises(ValueError, match="missing columns"):
        load(_write(tmp_path / "x.csv", [row], fields), registry=REGISTRY)


def test_env_switch_turns_exclusion_off(tmp_path, monkeypatch):
    from src.retrieval import index_exclusions

    path = _write(tmp_path / "x.csv", [_row()])
    monkeypatch.setattr(index_exclusions, "_registry", lambda path=None: REGISTRY)
    monkeypatch.delenv("INDEX_EXCLUDE_DOCUMENTS", raising=False)
    assert index_exclusions.excluded_ids(path) == frozenset({"broken"})
    monkeypatch.setenv("INDEX_EXCLUDE_DOCUMENTS", "0")
    assert index_exclusions.excluded_ids(path) == frozenset()
    monkeypatch.setenv("INDEX_EXCLUDE_DOCUMENTS", "1")
    assert index_exclusions.excluded_ids(path) == frozenset({"broken"})


def test_cache_follows_file_changes(tmp_path, monkeypatch):
    import os

    from src.retrieval import index_exclusions

    path = _write(tmp_path / "x.csv", [_row()])
    monkeypatch.setattr(index_exclusions, "_registry", lambda path=None: REGISTRY)
    monkeypatch.delenv("INDEX_EXCLUDE_DOCUMENTS", raising=False)
    assert index_exclusions.excluded_ids(path) == frozenset({"broken"})
    _write(path, [_row(document_id="other", title="다른 고시")])
    stat = path.stat()
    os.utime(path, (stat.st_atime, stat.st_mtime + 10))
    assert index_exclusions.excluded_ids(path) == frozenset({"other"})


def test_candidate_indices_drops_excluded_documents(tmp_path, monkeypatch):
    from src.retrieval import index_exclusions
    from src.retrieval.bm25_retriever import candidate_indices

    chunks = [{"chunk_id": "a", "chunk_type": "article", "document_id": "broken", "text": "표시"},
              {"chunk_id": "b", "chunk_type": "article", "document_id": "clean", "text": "표시"}]
    statuses = {"broken": "past", "clean": "current"}
    monkeypatch.setattr(index_exclusions, "excluded_ids", lambda *a, **k: frozenset({"broken"}))
    kept = candidate_indices(chunks, statuses, "all")
    assert [chunks[i]["chunk_id"] for i in kept] == ["b"]
    monkeypatch.setattr(index_exclusions, "excluded_ids", lambda *a, **k: frozenset())
    assert len(candidate_indices(chunks, statuses, "all")) == 2


def test_shipped_file_is_valid_and_documents_exist():
    """data/index_excluded_documents.csv 가 문서 목록표와 맞는지."""
    from src.retrieval.index_exclusions import EXCLUSIONS_PATH, _registry, load

    known = _registry()
    if not known or not EXCLUSIONS_PATH.exists():
        pytest.skip("문서 목록표 또는 제외 목록 파일이 없음")
    rows = load()
    for doc, row in rows.items():
        assert doc in known
        assert row["replacement_document_id"] in known
        assert row["replacement_document_id"] not in rows, f"대체 판도 제외 목록에 있음: {doc}"
