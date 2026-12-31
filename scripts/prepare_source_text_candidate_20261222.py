"""Regenerate all approved text from source, then attach preserved legacy IDs."""

import collections
import csv
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.audit_source_regeneration_20261222 import source_rows  # noqa: E402

CURRENT = ROOT / "data/data_chunking/text_chunks.jsonl"
OUTPUT = ROOT / "tmp/chunking_candidate_20261222/source_text_chunks.jsonl"
REPORT = ROOT / "tmp/chunking_candidate_20261222/source_id_mapping_report.json"


def main():
    current = collections.defaultdict(list)
    with CURRENT.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            current[row["document_id"]].append(row)
    with (ROOT / "data/document_registry.csv").open(encoding="utf-8-sig", newline="") as handle:
        registry = {r["document_id"]: r for r in csv.DictReader(handle)}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    mapping, inputs = [], []
    with OUTPUT.open("w", encoding="utf-8", newline="\n") as target:
        for doc_id, old_rows in current.items():
            source_path = registry[doc_id]["source_path"]
            source_file = ROOT / source_path
            new_rows = [r for r in source_rows(doc_id, source_path) if r.get("text")]
            if [r["text"] for r in new_rows] != [r["text"] for r in old_rows]:
                raise ValueError(f"source text differs: {doc_id}")
            inputs.append({"document_id": doc_id, "source_path": source_path,
                           "sha256": hashlib.sha256(source_file.read_bytes()).hexdigest()})
            for old, new in zip(old_rows, new_rows):
                if new.get("chunk_id") != old["chunk_id"]:
                    mapping.append({"document_id": doc_id, "source_generated_id": new.get("chunk_id"),
                                    "preserved_id": old["chunk_id"]})
                # Source content is authoritative. Existing IDs and historical metadata
                # stay until the documented correction stages run on this candidate.
                output = dict(old)
                output["text"] = new["text"]
                assert output["source_path"] == source_path
                target.write(json.dumps(output, ensure_ascii=False, separators=(",", ":")) + "\n")
    report = {"text_documents": len(current), "source_inputs": inputs,
              "id_mapping_count": len(mapping), "id_mapping": mapping,
              "output_sha256": hashlib.sha256(OUTPUT.read_bytes()).hexdigest()}
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"text_documents": len(current), "id_mapping_count": len(mapping),
                      "output_sha256": report["output_sha256"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
