import json

from src.data_chunking import chunk_store as CS


def test_index_corpus_excludes_records_and_parents_preserving_store_order(tmp_path, monkeypatch):
    from src.retrieval.corpus import load_index_chunks, corpus_version

    path = tmp_path / "chunks.jsonl"
    rows = [
        {"chunk_id": "z", "chunk_type": "guide", "text": "광고"},
        {"chunk_id": "parent", "chunk_type": "table", "table_role": "parent"},
        {"chunk_id": "record", "chunk_type": "record"},
        {"chunk_id": "a", "chunk_type": "item", "text": "표시"},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    monkeypatch.setattr(CS, "TEXT_PATH", path)
    monkeypatch.setattr(CS, "is_split", lambda: True)
    assert [r["chunk_id"] for r in load_index_chunks(path)] == ["z", "a"]
    assert [r["chunk_id"] for r in load_index_chunks(path)] == [r["chunk_id"] for r in CS.iter_retrieval_chunks()]
    assert len(corpus_version(path)) == 12


def test_duplicate_chunk_ids_are_rejected(tmp_path):
    import pytest
    from src.retrieval.corpus import load_index_chunks

    path = tmp_path / "chunks.jsonl"
    row = json.dumps({"chunk_id": "same", "chunk_type": "guide"})
    path.write_text(row + "\n" + row, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_index_chunks(path)
