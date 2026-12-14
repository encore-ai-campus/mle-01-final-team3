"""Check exported CQ source IDs and quoted text against the local chunk release."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from src.data_chunking import chunk_store as store


SOURCE_COLUMNS = ("출처청크", "인정출처", "조항ID", "처분원문청크", "청크", "기능성출처", "근거조항")
QUOTE_COLUMNS = {"rcq_01_claim_violation": ("출처청크", "근거인용"),
                 "rcq_12_provenance_trace": ("청크", "근거표시")}


def compact(value: str) -> str:
    return "".join(str(value).split())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((args.results / "manifest.json").read_text(encoding="utf-8"))
    rows_by_cq = {}
    wanted = set()
    for item in manifest["queries"]:
        with (args.results / item["file"]).open(encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh]
        rows_by_cq[item["cq"]] = rows
        wanted.update(str(row[key]) for row in rows for key in SOURCE_COLUMNS if row.get(key))
    paths = [store.TEXT_PATH]
    paths.extend(path for path in store.record_paths() if path.stem in {cid.split(":", 1)[0] for cid in wanted})
    chunks = {}
    for path in paths:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                chunk = json.loads(line)
                if chunk.get("chunk_id") in wanted:
                    chunks[chunk["chunk_id"]] = chunk
    counts = defaultdict(Counter)
    exceptions = []
    for cq, rows in rows_by_cq.items():
        for row_no, row in enumerate(rows, 1):
            for key in SOURCE_COLUMNS:
                if not row.get(key):
                    continue
                cid = str(row[key])
                counts[cq]["source_references"] += 1
                chunk = chunks.get(cid)
                if chunk is None:
                    counts[cq]["missing_source_references"] += 1
                    exceptions.append({"cq": cq, "row": row_no, "issue": "source_id_missing",
                                       "column": key, "chunk_id": cid, "quote": ""})
                elif chunk.get("document_id") != cid.split(":", 1)[0]:
                    counts[cq]["document_id_mismatches"] += 1
                    exceptions.append({"cq": cq, "row": row_no, "issue": "document_id_mismatch",
                                       "column": key, "chunk_id": cid, "quote": ""})
            if cq in QUOTE_COLUMNS:
                source_key, quote_key = QUOTE_COLUMNS[cq]
                quote, cid = row.get(quote_key), row.get(source_key)
                if not quote or not cid:
                    continue
                counts[cq]["quote_checks"] += 1
                chunk = chunks.get(str(cid))
                if chunk and compact(quote) not in compact(chunk.get("text") or ""):
                    counts[cq]["quote_mismatches"] += 1
                    exceptions.append({"cq": cq, "row": row_no, "issue": "quote_not_in_chunk",
                                       "column": quote_key, "chunk_id": str(cid), "quote": str(quote)})
    args.out.mkdir(parents=True, exist_ok=False)
    summary = {"results": str(args.results), "rows": {cq: len(rows) for cq, rows in rows_by_cq.items()},
               "unique_source_ids": len(wanted), "found_source_ids": len(chunks),
               "files_scanned": [str(p) for p in paths],
               "by_cq": {cq: dict(count) for cq, count in sorted(counts.items())},
               "exception_counts": dict(Counter(e["issue"] for e in exceptions))}
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    with (args.out / "exceptions.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=("cq", "row", "issue", "column", "chunk_id", "quote"))
        writer.writeheader()
        writer.writerows(exceptions)
    print(json.dumps({"unique_source_ids": len(wanted), "found_source_ids": len(chunks),
                      "exceptions": summary["exception_counts"], "output": str(args.out)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
