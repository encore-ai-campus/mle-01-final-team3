"""Independently regenerate text documents from registered parsed sources for audit."""

import collections
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_chunking.reconcile_chunking_release import rebuild_ocr, chunk_txt_report, rebuild_admin_table
from src.data_chunking.law_pdf_parser import chunks as pdf_law_chunks
from src.data_chunking.add_law_documents import annex_parents
from src.data_chunking.structured_chunks import _admin_chunks, _law_chunks
from src.data_chunking.split_law_annexes import build as split_annexes
from src.data_chunking.split_notice_articles import build as split_notice_articles

CURRENT = ROOT / "data/data_chunking/text_chunks.jsonl"
OUT = ROOT / "tmp/chunking_candidate_20261222/source_regeneration_audit.json"
OCR_CASE_DOCUMENTS = {"fc1959b68d6d1e90", "fdb75433e5ba9e14"}


def source_rows(doc_id, source_path):
    path = ROOT / source_path
    if path.suffix == ".txt":
        return chunk_txt_report(doc_id, source_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return [{"chunk_id": f"{doc_id}:R{i:06d}", "text": json.dumps(rec, ensure_ascii=False)}
                for i, rec in enumerate(data, 1)]
    if "pages" in data:
        return rebuild_ocr(doc_id, source_path, doc_id in OCR_CASE_DOCUMENTS)[0]
    if "articles" in data:
        rows = pdf_law_chunks(data, doc_id, source_path)
        if "법령" in data:
            rows += annex_parents(data, doc_id, source_path)
            rows, _ = split_annexes(rows)
        return rows
    if "법령" in data:
        rows = [r for r in _law_chunks(data, doc_id, source_path) if r["text"].strip()]
        occurrences = collections.Counter()
        for row in rows:
            base_id = row["chunk_id"]
            occurrences[base_id] += 1
            if occurrences[base_id] > 1:
                row["chunk_id"] = row["source_chunk_id"] = f"{base_id}:V{occurrences[base_id]:03d}"
        rows, _ = split_annexes(rows)
        rows, _ = split_notice_articles(rows)
        return rows
    if "AdmRulService" in data:
        annex = data["AdmRulService"].get("별표", {})
        if isinstance(annex, dict) and isinstance(annex.get("별표단위"), dict):
            annex["별표단위"] = [annex["별표단위"]]
        rows = []
        for row in _admin_chunks(data, doc_id, source_path):
            if row["chunk_type"] == "table":
                parent, children = rebuild_admin_table(row)
                rows.extend([parent, *children])
            else:
                rows.append(row)
        rows, _ = split_notice_articles(rows)
        return rows
    raise ValueError(f"unknown source format: {source_path}")


def main():
    current = collections.defaultdict(list)
    with CURRENT.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            current[row["document_id"]].append(row)
    with (ROOT / "data/document_registry.csv").open(encoding="utf-8-sig", newline="") as handle:
        registry = {row["document_id"]: row for row in csv.DictReader(handle)}
    docs = []
    for doc_id, rows in current.items():
        source_path = registry[doc_id]["source_path"]
        try:
            regenerated = source_rows(doc_id, source_path)
            old_text = [r["text"] for r in rows]
            new_text = [r["text"] for r in regenerated if r.get("text")]
            exact = old_text == new_text
            same_multiset = collections.Counter(old_text) == collections.Counter(new_text)
            docs.append({"document_id": doc_id, "source_path": source_path,
                         "current_count": len(rows), "source_count": len(new_text),
                         "text_sequence_equal": exact, "text_multiset_equal": same_multiset,
                         "error": None})
        except Exception as exc:
            docs.append({"document_id": doc_id, "source_path": source_path,
                         "current_count": len(rows), "source_count": None,
                         "text_sequence_equal": False, "text_multiset_equal": False,
                         "error": f"{type(exc).__name__}: {exc}"})
    result = {"document_count": len(docs),
              "exact_count": sum(d["text_sequence_equal"] for d in docs),
              "same_multiset_count": sum(d["text_multiset_equal"] for d in docs),
              "error_count": sum(d["error"] is not None for d in docs),
              "documents": docs}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "documents"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
