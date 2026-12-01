import json

from src.data_chunking import split_law_annexes as SA, reconcile_chunking_release as RC
from src.data_extraction import provision_index as PI, legal_parser as L


def rows():
    base = {"document_id": "D", "source_path": "law.json", "paragraph": None, "item": None, "subitem": None, "parent_id": None}
    return [{**base, "chunk_id": "D:A041", "chunk_type": "article", "article": 41, "text": "제3장 위생", "source_span": "제41조"},
            {**base, "chunk_id": "D:A041:V002", "chunk_type": "article", "article": 41, "text": "제41조(교육)", "source_span": "제41조"},
            {**base, "chunk_id": "D:A041:V003", "chunk_type": "article", "article": 41, "text": "제41조의2(책임자)", "source_span": "제41조의2"},
            {**base, "chunk_id": "D:A041:V003:P001", "chunk_type": "paragraph", "article": 41, "paragraph": 1, "text": "① 책임자를 둔다", "source_span": "제41조의2 제1항", "parent_id": "D:A041:V003"}]


def test_existing_chunks_gain_branch_metadata_and_heading_is_not_an_article():
    repaired, _ = SA.build(rows())
    assert repaired[0]["chunk_type"] == "guide" and repaired[0]["article"] is None
    assert repaired[1].get("article_sub") is None
    assert repaired[2]["article_sub"] == repaired[3]["article_sub"] == 2
    assert [r["chunk_id"] for r in repaired] == [r["chunk_id"] for r in rows()]


def test_legacy_child_inherits_article_branch_without_reading_v_suffix():
    legacy = rows()[1:]
    legacy[-1]["source_span"] = "제41조 제1항"
    repaired, _ = SA.build(legacy)
    assert repaired[-1]["article_sub"] == 2


def test_index_separates_heading_duplicate_from_article_branch(tmp_path, monkeypatch):
    path = tmp_path / "chunks.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows()), encoding="utf-8")
    monkeypatch.setattr(PI, "_registry", lambda: {"D": {"title": "식품위생법"}})
    idx = PI.build(path, tmp_path / "index.json")["provisions"]
    assert idx["식품위생법|41||||"][0]["provision_id"] == "D:A041:V002"
    assert idx["식품위생법|41|2|||"][0]["provision_id"] == "D:A041:V003"
    assert idx["식품위생법|41|2|1||"][0]["provision_id"] == "D:A041:V003:P001"


def test_legal_entity_uses_branch_and_skips_heading():
    assert L.from_law_chunk(rows()[0]) is None
    rec = L.from_law_chunk(rows()[3])
    prov = next(e for e in rec["entities"] if e["entity_type"] == "LegalProvision")
    assert prov["attributes"]["article_sub"] == 2


def test_api_chunker_branches_are_explicit_and_inherited(tmp_path, monkeypatch):
    source = {"법령": {"조문": {"조문단위": [
        {"조문번호": "41", "조문내용": "제3장 위생"},
        {"조문번호": "41", "조문내용": "제41조(교육)"},
        {"조문번호": "41", "조문가지번호": "2", "조문내용": "제41조의2(책임자)", "항": [{"항내용": "① 책임자를 둔다"}]}]}}}
    (tmp_path / "law.json").write_text(json.dumps(source), encoding="utf-8")
    monkeypatch.setattr(RC, "REPO", tmp_path)
    result = RC.chunk_additional_law("D", "law.json")
    assert result[0]["chunk_type"] == "guide"
    branch = [r for r in result if r.get("article_sub") == 2]
    assert len(branch) == 2
    assert all(":S002" in r["chunk_id"] for r in branch)
    assert branch[1]["parent_id"] == branch[0]["chunk_id"]
