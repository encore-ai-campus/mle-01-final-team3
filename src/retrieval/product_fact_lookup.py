"""Read confirmed individual-recognition facts from structured source records.

The recognition number identifies an ingredient, not a product. Callers must
only attach the returned facts to a product whose number came from confirmed
product data or an explicitly scoped evaluation fixture.
"""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import re

from src.data_extraction.structured_mapper import functional_claim_text
from src.retrieval.evidence_contract import Evidence


RECORD_DOCS = ("3422fc7d2d8aad23", "389128677e1eb090")
ROOT = Path(__file__).resolve().parents[2]
_NUMBER = re.compile(r"^(?:기능성원료인정)?\s*(?:New)?\s*제?\s*(\d{4})\s*-\s*(\d+)\s*(?:호)?$", re.I)
_SUFFIX = re.compile(r"\([^)]*\d{4}\s*-\s*\d+\s*호?\)", re.I)


def canonical_recognition_no(raw: str | None) -> str | None:
    """Accept only a complete recognition-number spelling and return YYYY-N."""
    match = _NUMBER.fullmatch(str(raw or "").strip())
    return f"{match.group(1)}-{int(match.group(2))}" if match else None


def _ingredient_name(raw: str) -> str:
    return re.sub(r"\s+", "", _SUFFIX.sub("", raw or "")).casefold()


class ProductFactIndex:
    def __init__(self, source_root: Path = ROOT):
        self.source_root = Path(source_root)
        self.by_number: dict[str, list[dict]] = defaultdict(list)
        for document_id in RECORD_DOCS:
            record_path = self.source_root / "data" / "data_chunking" / "records" / f"{document_id}.jsonl"
            with record_path.open(encoding="utf-8") as source:
                for line in source:
                    chunk = json.loads(line)
                    fields = json.loads(chunk["text"])
                    number = canonical_recognition_no(fields.get("HF_FNCLTY_MTRAL_RCOGN_NO"))
                    name = fields.get("RAWMTRL_NM") or fields.get("APLC_RAWMTRL_NM") or ""
                    claim = functional_claim_text(fields)
                    source_path = chunk.get("source_path")
                    if not number or not name.strip() or not claim or not source_path:
                        continue
                    if not (self.source_root / source_path).is_file():
                        continue
                    raw_claim = fields.get("PRIMARY_FNCLTY") or fields.get("FNCLTY_CN")
                    quoted = json.dumps(raw_claim, ensure_ascii=False)[1:-1]
                    start = chunk["text"].find(quoted)
                    if start < 0:
                        continue
                    self.by_number[number].append({"chunk": chunk, "name": name, "claim": claim,
                                                   "quote": quoted, "start": start})
        self.conflicts = {
            number: [row["chunk"]["chunk_id"] for row in sorted(rows, key=lambda row: row["chunk"]["chunk_id"])]
            for number, rows in self.by_number.items()
            if len({_ingredient_name(row["name"]) for row in rows}) > 1
        }

    def lookup(self, recognition_no: str | None, *, limit: int | None = None) -> list[Evidence]:
        number = canonical_recognition_no(recognition_no)
        if number is None:
            return []
        records = sorted(self.by_number.get(number, []), key=lambda row: row["chunk"]["chunk_id"])
        # The same official number occasionally names different ingredients in the
        # source files. Such records cannot be attributed to a product automatically.
        if number in self.conflicts:
            return []
        groups: dict[str, list[dict]] = defaultdict(list)
        for row in records:
            groups[re.sub(r"\s+", "", row["claim"])].append(row)
        result = []
        for group in groups.values():
            primary = group[0]
            chunk = primary["chunk"]
            def source_of(row):
                item = row["chunk"]
                return {"url": None, "path": item["source_path"], "page": item.get("source_page"),
                        "span": item.get("source_span") or None}
            result.append(Evidence(
                evidenceType="PRODUCT_FACT", documentId=chunk["document_id"], chunkId=chunk["chunk_id"],
                documentTitle=Path(chunk["source_path"]).stem, documentVersion=None, citation=number,
                quote=primary["quote"], quoteStartOffset=primary["start"],
                quoteEndOffset=primary["start"] + len(primary["quote"]), source=source_of(primary),
                effectiveFrom=None, effectiveTo=None, temporalStatus="UNKNOWN", applicability="CONFIRMED",
                conditions=[f"인정번호 {number}", f"원료명 {primary['name']}"],
                score={"retrieval": 1.0, "rerank": None},
                factText=primary["claim"],
                supportingSources=[{"documentId": row["chunk"]["document_id"],
                                    "chunkId": row["chunk"]["chunk_id"], "source": source_of(row)}
                                   for row in group[1:]],
            ))
        return result[:limit] if limit is not None else result
