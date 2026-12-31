"""Stream source records and compare them with the ten stored record files."""

import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data/document_registry.csv"
RECORDS = ROOT / "data/data_chunking/records"
OUT = ROOT / "tmp/chunking_candidate_20261222/record_source_audit.json"


def array_records(path):
    decoder = json.JSONDecoder()
    with path.open(encoding="utf-8") as handle:
        buffer = handle.read(131072)
        match = re.search(r'"records"\s*:\s*\[', buffer)
        if not match:
            data = json.loads(buffer + handle.read())
            for rec in data if isinstance(data, list) else [data]:
                yield rec
            return
        buffer = buffer[match.end():]
        while True:
            buffer = buffer.lstrip(" \r\n\t,")
            if buffer.startswith("]"):
                return
            try:
                record, end = decoder.raw_decode(buffer)
            except json.JSONDecodeError:
                more = handle.read(131072)
                if not more:
                    raise ValueError(f"incomplete records array: {path}")
                buffer += more
                continue
            yield record
            buffer = buffer[end:]
            if len(buffer) < 65536:
                buffer += handle.read(131072)


def source_records(path):
    if path.suffix == ".jsonl":
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    yield json.loads(line)
    else:
        yield from array_records(path)


def main():
    with REGISTRY.open(encoding="utf-8-sig", newline="") as handle:
        registry = {r["document_id"]: r for r in csv.DictReader(handle)}
    report = []
    for target in sorted(RECORDS.glob("*.jsonl")):
        doc_id = target.stem
        source = ROOT / registry[doc_id]["source_path"]
        count = mismatches = id_mismatches = 0
        examples = []
        with target.open(encoding="utf-8") as existing:
            source_iter = iter(source_records(source))
            for line in existing:
                chunk = json.loads(line)
                record = next(source_iter, None)
                if record is None:
                    mismatches += 1
                    if len(examples) < 3:
                        examples.append({"row": count + 1, "reason": "source ended"})
                    count += 1
                    continue
                stored = chunk.get("original_fields")
                if stored is None:
                    try:
                        stored = json.loads(chunk["text"])
                    except (ValueError, KeyError):
                        stored = chunk.get("text")
                if stored != record:
                    mismatches += 1
                    if len(examples) < 3:
                        examples.append({"row": count + 1, "chunk_id": chunk["chunk_id"],
                                         "reason": "source fields differ"})
                if doc_id == "d5de46c63314d48d":
                    expected_id = f"{doc_id}:METADATA"
                elif chunk.get("record_type") in ("product", "product_with_raw_materials"):
                    source_id = record.get("PRDLST_REPORT_NO") or f"MISSING-{count + 1:07d}"
                    expected_id = f"{doc_id}:{chunk['record_type'].upper()}:{source_id}"
                elif doc_id == "3e85ebc3edc60881":
                    expected_id = f"{doc_id}:R{count + 1:07d}"
                else:
                    expected_id = f"{doc_id}:R{count + 1:06d}"
                if chunk["chunk_id"] != expected_id:
                    id_mismatches += 1
                    if len(examples) < 3:
                        examples.append({"row": count + 1, "chunk_id": chunk["chunk_id"],
                                         "expected_id": expected_id, "reason": "ID differs"})
                count += 1
            extra = next(source_iter, None) is not None
        report.append({"document_id": doc_id, "source_path": registry[doc_id]["source_path"],
                       "record_count": count, "field_mismatch_count": mismatches,
                       "id_mismatch_count": id_mismatches,
                       "source_has_extra_records": extra, "examples": examples})
        print(doc_id, count, mismatches, id_mismatches, extra, flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
