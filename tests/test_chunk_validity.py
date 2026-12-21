"""조항(청크) 단위 시행 기간 덮어쓰기(src/retrieval/chunk_validity.py)."""
import json

import pytest

from src.retrieval import chunk_validity as CV

HEADER = ",".join(CV.FIELDS) + "\n"


def _write_chunks(path, chunks):
    path.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks), encoding="utf-8")


def _read_chunks(path):
    return {json.loads(l)["chunk_id"]: json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()}


def _overrides(path, rows):
    path.write_text("\ufeff" + HEADER + "".join(rows), encoding="utf-8")


def test_apply_sets_fields_and_is_idempotent(tmp_path):
    text, csv_path = tmp_path / "text.jsonl", tmp_path / "ov.csv"
    _write_chunks(text, [{"chunk_id": "D:PG006:S0037", "text": "8)"}, {"chunk_id": "D:PG001:S0001", "text": "x"}])
    _overrides(csv_path, ["D:PG006:S0037,2026-05-12,,True,manual:test,note,https://www.law.go.kr/x\n"])

    assert CV.apply(text, csv_path) == {"rows": 1, "changed_chunks": 1, "cleared_chunks": 0}
    got = _read_chunks(text)
    assert got["D:PG006:S0037"]["effective_from"] == "2026-05-12"
    assert got["D:PG006:S0037"]["effective_to"] is None
    assert got["D:PG006:S0037"]["validity_verified"] is True
    assert got["D:PG006:S0037"]["validity_basis"] == "manual:test"
    assert "effective_from" not in got["D:PG001:S0001"]
    assert CV.apply(text, csv_path)["changed_chunks"] == 0


def test_removed_row_clears_only_fields_this_module_added(tmp_path):
    text, csv_path = tmp_path / "text.jsonl", tmp_path / "ov.csv"
    _write_chunks(text, [
        {"chunk_id": "A", "effective_from": "2026-05-12", "validity_verified": True, "validity_basis": "manual:test"},
        {"chunk_id": "B", "effective_from": "2020-01-01"},   # 다른 경로로 넣은 날짜는 건드리지 않음
    ])
    _overrides(csv_path, [])
    assert CV.apply(text, csv_path)["cleared_chunks"] == 1
    got = _read_chunks(text)
    assert "effective_from" not in got["A"] and "validity_basis" not in got["A"]
    assert got["B"]["effective_from"] == "2020-01-01"


def test_unknown_chunk_id_changes_nothing(tmp_path):
    text, csv_path = tmp_path / "text.jsonl", tmp_path / "ov.csv"
    _write_chunks(text, [{"chunk_id": "A"}])
    before = text.read_bytes()
    _overrides(csv_path, ["NOPE,2026-05-12,,True,manual:test,,\n"])
    with pytest.raises(ValueError, match="NOPE"):
        CV.apply(text, csv_path)
    assert text.read_bytes() == before


def test_check_mode_does_not_write(tmp_path):
    text, csv_path = tmp_path / "text.jsonl", tmp_path / "ov.csv"
    _write_chunks(text, [{"chunk_id": "A"}])
    before = text.read_bytes()
    _overrides(csv_path, ["A,2026-05-12,,True,manual:test,,\n"])
    assert CV.apply(text, csv_path, write=False)["changed_chunks"] == 1
    assert text.read_bytes() == before


@pytest.mark.parametrize("row, message", [
    ("A,2026-05-12,,yes,manual:test,,\n", "validity_verified"),
    ("A,2026-05-12,,True,,,\n", "basis"),
    ("A,2026.05.12,,True,manual:test,,\n", "YYYY-MM-DD"),
])
def test_load_rejects_bad_rows(tmp_path, row, message):
    csv_path = tmp_path / "ov.csv"
    _overrides(csv_path, [row])
    with pytest.raises(ValueError, match=message):
        CV.load(csv_path)


def test_load_rejects_duplicates(tmp_path):
    csv_path = tmp_path / "ov.csv"
    _overrides(csv_path, ["A,2026-05-12,,True,manual:test,,\n"] * 2)
    with pytest.raises(ValueError, match="duplicate"):
        CV.load(csv_path)


def test_missing_file_means_no_overrides(tmp_path):
    assert CV.load(tmp_path / "absent.csv") == {}
