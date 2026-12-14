"""Validate reviewed entity exclusions against extraction inputs before graph writes."""

import csv
from collections import Counter
from pathlib import Path


def read_exclusions(path: Path) -> dict[str, tuple[str, str, str]]:
    """Return entity ID -> (label, source document ID, source chunk ID)."""
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        required = {"node_key", "label", "source_document_id", "source_chunk_id", "final_decision"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError(f"entity exclusion CSV is missing columns: {sorted(required - set(reader.fieldnames or []))}")
        exclusions = {}
        for row in reader:
            if row["final_decision"] != "EXCLUDE":
                continue
            key = row["node_key"]
            if not all((key, row["label"], row["source_document_id"], row["source_chunk_id"])):
                raise ValueError("entity exclusion CSV has a blank identity field")
            if key in exclusions:
                raise ValueError(f"duplicate excluded entity ID: {key}")
            exclusions[key] = (row["label"], row["source_document_id"], row["source_chunk_id"])
    if not exclusions:
        raise ValueError("entity exclusion CSV has no EXCLUDE rows")
    return exclusions


def read_exclusion_files(paths) -> dict[str, tuple[str, str, str]]:
    """Merge several reviewed decision CSVs; an entity may be excluded by only one file."""
    merged: dict[str, tuple[str, str, str]] = {}
    for path in paths:
        for key, value in read_exclusions(Path(path)).items():
            if key in merged:
                raise ValueError(f"duplicate excluded entity ID across files: {key}")
            merged[key] = value
    return merged


def validate_exclusions(records, exclusions: dict[str, tuple[str, str, str]], node_label) -> None:
    """Fail closed if a decision is stale or an excluded entity has a relationship."""
    seen = Counter()
    for record in records:
        source = record.get("source") or {}
        entities = record.get("entities") or []
        product_rows = {r["object_id"] for r in record.get("relationships", []) if r["predicate"] == "CONTAINS"}
        for entity in entities:
            key = entity["entity_id"]
            if key not in exclusions:
                continue
            actual = (node_label(entity, key in product_rows), source.get("document_id"), source.get("chunk_id"))
            if actual != exclusions[key]:
                raise ValueError(f"excluded entity differs from reviewed source: {key}")
            seen[key] += 1
        for rel in record.get("relationships", []):
            if rel["subject_id"] in exclusions or rel["object_id"] in exclusions:
                if rel.get("relationship_status") not in {"system_candidate", "unresolved"}:
                    raise ValueError(f"excluded entity is referenced by confirmed relationship: {rel['relationship_id']}")
    if set(seen) != set(exclusions) or any(n != 1 for n in seen.values()):
        raise ValueError(f"entity exclusions differ from extraction inputs: matched {len(seen)}/{len(exclusions)}")
