import json

from scripts.retry_exact_legal import reprocess


def test_reprocess_writes_only_changed_selected_records(tmp_path):
    source = tmp_path / "llm.jsonl"
    candidates = tmp_path / "candidates.jsonl"
    output = tmp_path / "retry.jsonl"
    legal = {"extraction_id": "ex-1", "source": {"chunk_id": "D:1"}, "entities": [
        {"entity_id": "doc", "entity_type": "LegalDocument", "mention": "건강기능식품에 관한 법률",
         "official_id": None, "attributes": {}},
        {"entity_id": "p", "entity_type": "LegalProvision", "mention": "제15조",
         "official_id": None, "attributes": {}},
    ], "relationships": []}
    other = {"extraction_id": "ex-2", "source": {"chunk_id": "D:2"},
             "entities": [], "relationships": []}
    source.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n"
                              for row in (legal, other)), encoding="utf-8")
    candidates.write_text(json.dumps({"record_id": "ex-1"}) + "\n", encoding="utf-8")
    summary = reprocess([source], candidates, output)
    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert summary == {"selected_records": 1, "written_records": 1,
                       "mapped_provisions": 1, "mapped_documents": 1}
    assert len(rows) == 1 and rows[0]["extraction_id"] == "ex-1"
    assert rows[0]["entities"][1]["official_id"] == "0265d6e9e6e846f8:A015"
