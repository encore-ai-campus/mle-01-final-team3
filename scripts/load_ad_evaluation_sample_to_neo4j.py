"""Build the evaluation sample from extraction_result and load/verify Neo4j."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from dotenv import load_dotenv
from neo4j import GraphDatabase, TrustAll

ROOT = Path(__file__).resolve().parents[1]
TARGET = "fc1959b68d6d1e90:PG012:S0039"
UNKNOWN = "\ubbf8\ud655\uc778"
DEFAULT_SAMPLE = next(p for p in ROOT.glob("*.json") if p.name != "chunk_schema.json")
DEFAULT_CHUNK = ROOT / "data/data_chunking_v2/structured_chunks-001.jsonl.crdownload"

def records(path: Path):
    with path.open(encoding="utf-8") as fh:
        if path.suffix.lower() == ".jsonl":
            yield from (json.loads(line) for line in fh if line.strip())
        else:
            value = json.load(fh)
            yield from (value if isinstance(value, list) else [value])

def extraction_for(path: Path, chunk_id: str) -> dict:
    for record in records(path):
        source = record.get("source", {})
        if source.get("chunk_id") == chunk_id or source.get("source_chunk_id") == chunk_id:
            return record
    raise LookupError(f"No extraction_result for {chunk_id}: {path}")

def entity(entities, kind):
    return next((item for item in entities if item.get("entity_type") == kind), {})

def make_sample(chunk: dict, result: dict) -> dict:
    chunk_id = chunk["chunk_id"]
    source = result.get("source", {})
    if source.get("chunk_id") != chunk_id:
        raise ValueError("extraction_result source.chunk_id does not match chunk_id")
    entities = result.get("entities", [])
    claim = entity(entities, "AdvertisementClaim")
    quote = claim.get("mention") or chunk.get("text", "")
    quote_matches = bool(quote) and quote in chunk.get("text", "")
    verification = "CONFIRMED" if quote_matches and claim.get("extraction_status") == "source_confirmed" else "UNVERIFIED"
    def value(kind):
        item = entity(entities, kind)
        return item.get("official_id") or item.get("normalized_value") or UNKNOWN
    def mention(kind):
        return entity(entities, kind).get("mention") or UNKNOWN
    sid = chunk.get("source_chunk_id", chunk_id)
    return {
        "sample_id": f"AD-EVAL-{sid.replace(':', '-')}",
        "selection_basis": "final structured_chunks-001.jsonl.crdownload + extraction_result",
        "advertisement_id": value("Advertisement"),
        "advertisement_text": quote,
        "source": {"document_id": chunk["document_id"], "source_chunk_id": sid, "chunk_type": chunk["chunk_type"], "source_page": chunk.get("source_page"), "source_span": chunk.get("source_span"), "source_path": chunk.get("source_path")},
        "evaluation": {"violation_type_code": value("ViolationType"), "violation_type_name": mention("ViolationType"), "legal_provision": value("LegalProvision"), "quote": quote, "verification_status": verification, "quote_matches_source": quote_matches},
        "evidence": [{"evidence_id": f"EV-AD-EVAL-{sid.replace(':', '-')}", "predicate": "AdvertisementClaim source trace", "source_chunk_id": sid, "quote": quote, "verification_status": verification}],
        "neo4j_load_policy": {"create_confirmed_risk_edge": False, "create_confirmed_legal_edge": False},
        "extraction": {"result_record": result}
    }

def extract(chunk_path: Path, extraction_path: Path, output_path: Path, target: str = TARGET) -> dict:
    with chunk_path.open(encoding="utf-8") as fh:
        for line in fh:
            if target not in line:
                continue
            chunk = json.loads(line)
            if chunk.get("chunk_id") == target:
                sample = make_sample(chunk, extraction_for(extraction_path, target))
                output_path.write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                return sample
    raise LookupError(f"Final chunk not found: {target}")

LOAD = """MERGE (a:Advertisement {sample_id:$sid}) SET a.advertisement_id=$adid,a.text=$text MERGE (ac:AdvertisementClaim {claim_id:$cid}) SET ac.text=$text MERGE (e:Evidence {evidence_id:$eid}) SET e.source_chunk_id=$scid,e.quote=$quote,e.verification_status=$status MERGE (d:Document {document_id:$did}) SET d.source_path=$path MERGE (c:Chunk {chunk_id:$scid}) SET c.document_id=$did,c.text=$quote,c.source_page=$page,c.source_span=$span MERGE (a)-[:HAS_CLAIM]->(ac) MERGE (ac)-[:ASSERTS]->(e) MERGE (e)-[:CITES]->(c) MERGE (d)-[:HAS_CHUNK]->(c)"""
VERIFY = """MATCH p=(a:Advertisement {sample_id:$sid})-[:HAS_CLAIM]->(:AdvertisementClaim)-[:ASSERTS]->(:Evidence)-[:CITES]->(:Chunk)<-[:HAS_CHUNK]-(:Document) RETURN count(p) AS graph_paths"""

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--extract", action="store_true")
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--sample", type=Path, default=DEFAULT_SAMPLE)
    parser.add_argument("--chunk", type=Path, default=DEFAULT_CHUNK)
    parser.add_argument("--extraction", type=Path, required=True)
    args = parser.parse_args()
    sample_path = (ROOT / args.sample).resolve() if not args.sample.is_absolute() else args.sample.resolve()
    extraction_path = (ROOT / args.extraction).resolve() if not args.extraction.is_absolute() else args.extraction.resolve()
    if args.extract:
        extract(args.chunk.resolve(), extraction_path, sample_path)
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    load_dotenv(ROOT / ".env", override=False)
    uri, user, password, database = os.getenv("NEO4J_URI"), os.getenv("NEO4J_USERNAME", "neo4j"), os.getenv("NEO4J_PASSWORD"), os.getenv("NEO4J_DATABASE", "neo4j")
    if not uri or not password:
        raise RuntimeError("NEO4J_URI and NEO4J_PASSWORD are required")
    options = {}
    if os.getenv("NEO4J_TRUST_ALL", "").lower() in {"1", "true", "yes"}:
        uri = "neo4j://" + uri.split("://", 1)[1] if uri.startswith("neo4j+") else uri
        options = {"encrypted": True, "trusted_certificates": TrustAll()}
    driver = GraphDatabase.driver(uri, auth=(user, password), **options)
    sid = sample["sample_id"]; ev = sample["evidence"][0]
    params = {"sid": sid, "adid": sample["advertisement_id"], "text": sample["advertisement_text"], "cid": sid + ":CLAIM", "eid": ev["evidence_id"], "scid": ev["source_chunk_id"], "quote": ev["quote"], "status": ev["verification_status"], "did": sample["source"]["document_id"], "path": sample["source"]["source_path"], "page": sample["source"].get("source_page"), "span": sample["source"].get("source_span")}
    try:
        with driver.session(database=database) as session:
            if not args.verify_only:
                session.run(LOAD, **params).consume()
            print(json.dumps(dict(session.run(VERIFY, sid=sid).single()), ensure_ascii=False, indent=2))
    finally:
        driver.close()

if __name__ == "__main__":
    main()
