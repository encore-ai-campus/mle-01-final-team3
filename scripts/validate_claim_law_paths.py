"""Re-extract local text corpus and check claim/type/law paths without an LLM or DB writes.

Run after python -m src.data_chunking.split_law_annexes. The JSONL is suitable
for extraction_loader; the report distinguishes descriptions and quoted claims.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.data_chunking import chunk_store as CS
from src.data_extraction import common as C, legal_parser as L, pattern_extractor as PE
from src.data_extraction import provision_index as PI, structured_mapper as SM
from src.data_extraction.llm_verify import apply_verdicts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "output/claim_law_repair")
    args = parser.parse_args()
    import jsonschema
    validator = jsonschema.Draft202012Validator(json.loads(
        (ROOT / "data/data_extraction/extraction_result.schema.json").read_text(encoding="utf-8")))
    counts = Counter()
    counts["enforcement_descriptions"] = 0
    counts["enforcement_unquoted_claims"] = 0
    errors = []
    args.out.mkdir(parents=True, exist_ok=True)
    with CS.TEXT_PATH.open(encoding="utf-8") as source, (args.out / "extractions.jsonl").open("w", encoding="utf-8") as out:
        for line in source:
            chunk = json.loads(line)
            fields = C.record_fields(chunk)
            kind = SM.detect_kind(chunk, fields)
            if kind == "enforcement":
                rec = SM.extract(chunk)
                group = "enforcement"
                counts["enforcement_records"] += 1
                if rec["entities"][0]["attributes"].get("ad_related"):
                    counts["ad_related_enforcement"] += 1
            elif chunk.get("chunk_type") in PI.LEGAL_CHUNK_TYPES:
                rec = L.from_law_chunk(chunk)
                group = "legal"
            elif chunk.get("chunk_type") == "case" and not fields:
                rec = PE.extract_from_chunk(chunk)
                # Exercise the downstream verdict filter too.
                rec = apply_verdicts(rec, {}) if rec else None
                group = "casebook"
            else:
                continue
            if rec is None:
                continue
            counts["records_written"] += 1
            for err in validator.iter_errors(rec):
                errors.append(f"{chunk['chunk_id']}: {err.message}")
            ids = {e["entity_id"] for e in rec["entities"]}
            claims = [e for e in rec["entities"] if e["entity_type"] == "AdvertisementClaim"]
            if group == "enforcement":
                quoted = set(SM.viltcn_claims(str(fields.get("VILTCN") or "")))
                for claim in claims:
                    if claim["mention"] not in quoted or claim["attributes"].get("claim_source") != "enforcement_viltcn":
                        counts["enforcement_unquoted_claims"] += 1
                        errors.append(f"{chunk['chunk_id']}: enforcement claim is not an advertisement quote")
            counts[f"{group}_claims"] += len(claims)
            counts[f"{group}_records_with_claims"] += bool(claims)
            counts["enforcement_descriptions"] += sum(e["attributes"].get("claim_source") == "enforcement_description" for e in claims)
            defined = {r["subject_id"] for r in rec["relationships"] if r["predicate"] == "DEFINED_BY"}
            risks = [r for r in rec["relationships"] if r["predicate"] == "INDICATES_RISK_OF"]
            counts[f"{group}_risk_links"] += len(risks)
            counts[f"{group}_records_with_risk"] += bool(risks)
            counts[f"{group}_complete_paths"] += sum(r["object_id"] in defined for r in risks)
            for rel in rec["relationships"]:
                if rel["subject_id"] not in ids or rel["object_id"] not in ids:
                    errors.append(f"{chunk['chunk_id']}: dangling {rel['relationship_id']}")
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
    index = PI.load()
    counts["branch_citation_keys"] = sum(bool(k.split("|")[2]) for k in index["provisions"])
    with CS.TEXT_PATH.open(encoding="utf-8") as source:
        chunks = {c["chunk_id"]: c for c in map(json.loads, source)}
    counts["branch_chunks"] = sum(bool(c.get("article_sub")) for c in chunks.values())
    counts["index_targets_that_are_headings"] = sum(
        chunks.get(hit["provision_id"], {}).get("chunk_type") == "guide"
        for hits in index["provisions"].values() for hit in hits)
    report = {"counts": dict(counts), "validation_errors": errors,
              "graph_loaded": False, "extractions": str(args.out / "extractions.jsonl")}
    (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    raise SystemExit(bool(errors))


if __name__ == "__main__":
    main()
