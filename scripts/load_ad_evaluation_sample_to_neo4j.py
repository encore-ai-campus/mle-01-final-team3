"""Extract the final chunk sample and load/verify it in Neo4j."""
from __future__ import annotations
import argparse, json, os
from pathlib import Path
from dotenv import load_dotenv
from neo4j import GraphDatabase, TrustAll

ROOT = Path(__file__).resolve().parents[1]
TARGET = "fc1959b68d6d1e90:PG012:S0039"
DEFAULT_SAMPLE = ROOT / "발표용_실제광고_평가샘플.json"
EXTRACTION_SCHEMA = ROOT / "data" / "data_extraction" / "extraction_result.schema.json"
DEFAULT_CHUNK = ROOT / "data" / "data_chunking_v2" / "structured_chunks-001.jsonl.crdownload"

def sample_path() -> Path:
    return DEFAULT_SAMPLE

def validate_extraction_contract(sample: dict) -> None:
    """Check the extraction schema's relevant enums without adding a dependency."""
    source = sample["source"]
    required_source = ("document_id", "source_chunk_id", "chunk_type")
    missing = [key for key in required_source if not source.get(key)]
    if missing:
        raise ValueError(f"source 필드 누락: {missing}")
    if sample["evaluation"].get("verification_status") not in {"UNVERIFIED", "CONFIRMED", "CANDIDATE", "REJECTED"}:
        raise ValueError("허용되지 않은 verification_status")
    for evidence in sample.get("evidence", []):
        if not evidence.get("source_chunk_id") or not evidence.get("quote"):
            raise ValueError("Evidence에는 source_chunk_id와 quote가 필요합니다.")
    if sample.get("neo4j_load_policy", {}).get("create_confirmed_risk_edge") is not False:
        raise ValueError("미확인 샘플은 CONFIRMED 위험 관계를 만들 수 없습니다.")
    if sample.get("neo4j_load_policy", {}).get("create_confirmed_legal_edge") is not False:
        raise ValueError("미확인 샘플은 CONFIRMED 법적 근거 관계를 만들 수 없습니다.")

def extract(chunk_path: Path, output: Path, target: str = TARGET) -> dict:
    with chunk_path.open(encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, 1):
            if target not in line: continue
            c = json.loads(line)
            if c.get("chunk_id") != target: continue
            text = c.get("text", "")
            sid = c.get("source_chunk_id", target)
            out = {
                "sample_id": f"AD-EVAL-{target.replace(':','-')}",
                "selection_basis": "final structured_chunks-001.jsonl.crdownload; chunk_type=case",
                "advertisement_id": "미확인", "advertisement_text": text,
                "source": {"document_id": c.get("document_id", "미확인"), "source_chunk_id": sid,
                           "chunk_type": c.get("chunk_type", "미확인"), "source_page": c.get("source_page", "미확인"),
                           "source_span": c.get("source_span", "미확인"), "source_path": c.get("source_path", "미확인")},
                "evaluation": {"violation_type_code": "미확인", "violation_type_name": "미확인",
                               "legal_provision": "미확인", "quote": text, "verification_status": "UNVERIFIED",
                               "reason": "최종 청크 원문에 광고 ID·위반 유형 코드·근거 조항이 명시되어 있지 않음"},
                "evidence": [{"evidence_id": f"EV-AD-EVAL-{target.replace(':','-')}",
                              "predicate": "AdvertisementClaim source trace", "source_chunk_id": sid,
                              "quote": text, "verification_status": "UNVERIFIED"}],
                "neo4j_load_policy": {"create_confirmed_risk_edge": False, "create_confirmed_legal_edge": False},
                "extraction": {"chunk_path": str(chunk_path.relative_to(ROOT)) if chunk_path.is_relative_to(ROOT) else str(chunk_path), "line_number": line_no}}
            output.write_text(json.dumps(out, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
            validate_extraction_contract(out)
            return out
    raise LookupError(target)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--extract", action="store_true"); ap.add_argument("--verify-only", action="store_true")
    ap.add_argument("--sample", type=Path, default=DEFAULT_SAMPLE); ap.add_argument("--chunk", type=Path, default=DEFAULT_CHUNK)
    a = ap.parse_args(); sp = (ROOT/a.sample).resolve() if not a.sample.is_absolute() else a.sample.resolve()
    if a.extract: extract(a.chunk.resolve(), sp)
    s = json.loads(sp.read_text(encoding="utf-8")); validate_extraction_contract(s); load_dotenv(ROOT/".env", override=False)
    uri, user, pwd, db = os.getenv("NEO4J_URI"), os.getenv("NEO4J_USERNAME","neo4j"), os.getenv("NEO4J_PASSWORD"), os.getenv("NEO4J_DATABASE","neo4j")
    if not uri or not pwd: raise RuntimeError("NEO4J_URI and NEO4J_PASSWORD are required")
    driver_options = {}
    if os.getenv("NEO4J_TRUST_ALL", "").lower() in {"1", "true", "yes"}:
        if uri.startswith("neo4j+"):
            uri = "neo4j://" + uri.split("://", 1)[1]
        driver_options = {"encrypted": True, "trusted_certificates": TrustAll()}
        print("WARNING: NEO4J_TRUST_ALL=1 enabled; use only for this controlled test.", flush=True)
    driver = GraphDatabase.driver(uri, auth=(user,pwd), **driver_options); sid=s["sample_id"]; cid=f"{sid}:CLAIM"; ev=s["evidence"][0]
    constraints=["CREATE CONSTRAINT ad_sample_unique IF NOT EXISTS FOR (n:Advertisement) REQUIRE n.sample_id IS UNIQUE","CREATE CONSTRAINT ad_claim_unique IF NOT EXISTS FOR (n:AdvertisementClaim) REQUIRE n.claim_id IS UNIQUE","CREATE CONSTRAINT evidence_unique IF NOT EXISTS FOR (n:Evidence) REQUIRE n.evidence_id IS UNIQUE","CREATE CONSTRAINT document_unique IF NOT EXISTS FOR (n:Document) REQUIRE n.document_id IS UNIQUE","CREATE CONSTRAINT chunk_unique IF NOT EXISTS FOR (n:Chunk) REQUIRE n.chunk_id IS UNIQUE"]
    load="""MERGE (a:Advertisement {sample_id:$sid}) SET a.advertisement_id=$adid,a.text=$text MERGE (ac:AdvertisementClaim {claim_id:$cid}) SET ac.text=$text MERGE (a)-[:HAS_CLAIM]->(ac) MERGE (e:Evidence {evidence_id:$eid}) SET e.source_chunk_id=$scid,e.quote=$quote,e.verification_status=$status MERGE (ac)-[:ASSERTS]->(e) MERGE (d:Document {document_id:$did}) SET d.source_path=$path MERGE (c:Chunk {chunk_id:$scid}) SET c.document_id=$did,c.source_chunk_id=$scid,c.chunk_type=$ctype,c.text=$quote,c.source_page=$page,c.source_span=$span MERGE (d)-[:HAS_CHUNK]->(c) MERGE (e)-[:CITES]->(c)"""
    repair="""MERGE (a:Advertisement {sample_id:$sid}) SET a.advertisement_id=$adid,a.text=$text
MERGE (ac:AdvertisementClaim {claim_id:$cid}) SET ac.text=$text
MERGE (e:Evidence {evidence_id:$eid}) SET e.source_chunk_id=$scid,e.quote=$quote,e.verification_status=$status
MERGE (d:Document {document_id:$did}) SET d.source_path=$path
MERGE (c:Chunk {chunk_id:$scid}) SET c.document_id=$did,c.source_chunk_id=$scid,c.chunk_type=$ctype,c.text=$quote,c.source_page=$page,c.source_span=$span
MERGE (a)-[:HAS_CLAIM]->(ac) MERGE (ac)-[:ASSERTS]->(e) MERGE (e)-[:CITES]->(c) MERGE (d)-[:HAS_CHUNK]->(c)
RETURN count(*) AS repaired"""
    verify="""MATCH (a:Advertisement {sample_id:$sid})-[:HAS_CLAIM]->(ac)-[:ASSERTS]->(e)-[:CITES]->(c)<-[:HAS_CHUNK]-(d) OPTIONAL MATCH (ac)-[r:INDICATES_RISK_OF {status:'CONFIRMED'}]->(:ViolationType)-[:DEFINED_BY]->(:LegalProvision) RETURN count(DISTINCT a) AS advertisements,count(DISTINCT ac) AS claims,count(DISTINCT e) AS evidence,count(DISTINCT c) AS chunks,count(DISTINCT d) AS documents,count(DISTINCT r) AS confirmed_risk_basis"""
    graph="""MATCH path=(a:Advertisement {sample_id:$sid})-[r1:HAS_CLAIM]->(ac:AdvertisementClaim)-[r2:ASSERTS]->(e:Evidence)-[r3:CITES]->(c:Chunk)<-[r4:HAS_CHUNK]-(d:Document) RETURN path, type(r1) AS has_claim, type(r2) AS asserts, type(r3) AS cites, type(r4) AS has_chunk"""
    edges="""MATCH p=(a:Advertisement {sample_id:$sid})-[:HAS_CLAIM]->(:AdvertisementClaim)-[:ASSERTS]->(:Evidence)-[:CITES]->(:Chunk)<-[:HAS_CHUNK]-(:Document) UNWIND relationships(p) AS r RETURN type(r) AS relationship, count(r) AS count"""
    try:
        with driver.session(database=db) as session:
            if not a.verify_only:
                for query in constraints: session.run(query).consume()
                params = dict(sid=sid,adid=s.get("advertisement_id","미확인"),text=s["advertisement_text"],cid=cid,eid=ev["evidence_id"],scid=ev["source_chunk_id"],quote=ev["quote"],status=ev.get("verification_status","UNVERIFIED"),did=s["source"]["document_id"],path=s["source"]["source_path"],ctype=s["source"].get("chunk_type"),page=s["source"].get("source_page"),span=s["source"].get("source_span"))
                session.run(load,**params).consume()
                session.run(repair,**params).consume()
            summary = dict(session.run(verify,sid=sid).single())
            paths = [dict(row) for row in session.run(graph, sid=sid)]
            edge_counts = [dict(row) for row in session.run(edges, sid=sid)]
            print(json.dumps({"summary": summary, "edge_counts": edge_counts, "graph_paths": paths}, ensure_ascii=False, indent=2, default=str))
    finally: driver.close()
if __name__ == "__main__": main()
