"""Reviewed exclusions must match the exact input before Neo4j writes begin."""

import csv

import pytest

from src.graph_loading import extraction_loader as loader
from src.graph_loading.entity_exclusions import read_exclusion_files, read_exclusions, validate_exclusions


def record(*, chunk="doc:C1", relations=()):
    return {
        "source": {"document_id": "doc", "chunk_id": chunk},
        "entities": [{"entity_id": "product:one", "entity_type": "Product", "mention": "one",
                      "normalized_value": "one", "official_id": None, "attributes": {}, "evidence": []}],
        "relationships": list(relations),
    }


def test_exclusion_filters_node_but_keeps_provenance():
    nodes, rels, stats = loader.record_rows(record(), exclude_entity_ids={"product:one"})
    assert stats["excluded_entity"] == 1
    assert {row["label"] for row in nodes} == {"Document", "Chunk"}
    assert [row["type"] for row in rels] == ["HAS_CHUNK"]


def test_exclusions_fail_on_source_drift_or_relationship():
    decisions = {"product:one": ("Product", "doc", "doc:C1")}
    validate_exclusions([record()], decisions, loader.node_label)
    with pytest.raises(ValueError, match="reviewed source"):
        validate_exclusions([record(chunk="doc:C2")], decisions, loader.node_label)
    with pytest.raises(ValueError, match="referenced by confirmed relationship"):
        validate_exclusions([record(relations=[{"relationship_id": "r1", "subject_id": "product:one",
                                               "object_id": "company:one", "predicate": "MANUFACTURES",
                                               "relationship_status": "source_confirmed"}])],
                            decisions, loader.node_label)
    validate_exclusions([record(relations=[{"relationship_id": "r2", "subject_id": "product:one",
                                            "object_id": "company:one", "predicate": "MANUFACTURES",
                                            "relationship_status": "system_candidate"}])], decisions, loader.node_label)
    with pytest.raises(ValueError, match="matched 0/1"):
        validate_exclusions([{"source": {}, "entities": [], "relationships": []}], decisions, loader.node_label)


def test_csv_reads_only_exclude_rows(tmp_path):
    path = tmp_path / "decisions.csv"
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["node_key", "label", "source_document_id",
                                                "source_chunk_id", "final_decision"])
        writer.writeheader()
        writer.writerow({"node_key": "product:one", "label": "Product", "source_document_id": "doc",
                         "source_chunk_id": "doc:C1", "final_decision": "EXCLUDE"})
        writer.writerow({"node_key": "product:two", "label": "Product", "source_document_id": "doc",
                         "source_chunk_id": "doc:C2", "final_decision": "HOLD"})
    assert read_exclusions(path) == {"product:one": ("Product", "doc", "doc:C1")}


def write_decisions(path, key, chunk):
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["node_key", "label", "source_document_id",
                                                "source_chunk_id", "final_decision"])
        writer.writeheader()
        writer.writerow({"node_key": key, "label": "Product", "source_document_id": "doc",
                         "source_chunk_id": chunk, "final_decision": "EXCLUDE"})


def test_several_files_merge_and_reject_overlap(tmp_path):
    first, second, overlap = tmp_path / "a.csv", tmp_path / "b.csv", tmp_path / "c.csv"
    write_decisions(first, "product:one", "doc:C1")
    write_decisions(second, "product:two", "doc:C2")
    write_decisions(overlap, "product:one", "doc:C1")
    assert set(read_exclusion_files([first, second])) == {"product:one", "product:two"}
    with pytest.raises(ValueError, match="across files"):
        read_exclusion_files([first, overlap])
