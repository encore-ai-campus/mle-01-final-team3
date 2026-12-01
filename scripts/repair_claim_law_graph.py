"""Refresh generated extractions in localhost kgeval and retire heading provisions.

Run validate_claim_law_paths.py first. Heading nodes are retained under
RetiredLegalProvision; affected properties/edges are snapshotted before repair.
"""
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.data_chunking import chunk_store as CS
from src.data_chunking.law_positions import HEADING
from src.graph_loading.extraction_loader import connect, load, schema_statements, LOAD_SOURCE


def main():
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    if urlparse(os.getenv("NEO4J_LOCAL_URI", "")).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("Only localhost kgeval is supported")
    output = ROOT / "output/claim_law_repair"
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    if report["validation_errors"]:
        raise SystemExit("Extraction validation failed")
    desired = set()
    desired_claim_ids = set()
    sources = set()
    with (output / "extractions.jsonl").open(encoding="utf-8") as source:
        for line in source:
            rec = json.loads(line)
            sources.add(rec["source"]["chunk_id"])
            desired_claim_ids.update(e["entity_id"] for e in rec["entities"]
                                     if e["entity_type"] == "AdvertisementClaim")
            desired.update((r["predicate"], r["subject_id"], r["object_id"])
                           for r in rec["relationships"])
    chunks = [json.loads(line) for line in CS.TEXT_PATH.open(encoding="utf-8")]
    articles = {(r["document_id"], r["article"]): r["chunk_id"] for r in chunks
                if r["chunk_type"] == "article" and not r.get("article_sub")}
    redirects = []
    for row in chunks:
        match = re.search(r":A(\d+)(?::V\d+)?$", row["chunk_id"])
        if row["chunk_type"] == "guide" and match and HEADING.match(row["text"]):
            target = articles.get((row["document_id"], int(match[1])))
            if target:
                redirects.append({"old": row["chunk_id"], "new": target})
    driver, _ = connect("local")
    try:
        with driver.session(database="kgeval") as session:
            invalid = session.run("""
                MATCH (claim:AdvertisementClaim)
                WHERE claim.load_source = $loader
                  AND claim.claim_source IN ['enforcement_description', 'enforcement_viltcn']
                  AND claim.source_chunk_id IN $sources
                  AND NOT claim.entity_id IN $desired_claim_ids
                OPTIONAL MATCH (claim)-[r]-(other)
                RETURN claim.entity_id AS entity_id, properties(claim) AS props,
                       collect({type: type(r), props: properties(r),
                                source: startNode(r).entity_id, target: endNode(r).entity_id,
                                other: properties(other)}) AS edges
                """, loader=LOAD_SOURCE, sources=sorted(sources), desired_claim_ids=sorted(desired_claim_ids)).data()
            if invalid:
                snapshot = output / "rejected_enforcement_claims.json"
                if not snapshot.exists():
                    snapshot.write_text(json.dumps(invalid, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            # Preserve the first pre-repair snapshot across repeat runs.
            snapshot_path = output / "heading_graph_snapshot.json"
            if not snapshot_path.exists():
                snapshot = session.run("""
                    UNWIND $rows AS row MATCH (p:LegalProvision {provision_id: row.old})
                    OPTIONAL MATCH (p)-[r]-(n)
                    RETURN row.old AS old, properties(p) AS props,
                           collect({type: type(r), props: properties(r),
                                    source: startNode(r).entity_id, target: endNode(r).entity_id}) AS edges
                    """, rows=redirects).data()
                snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            for statement in schema_statements():
                session.run(statement).consume()
            existing = session.run("""
                MATCH (a)-[r:INDICATES_RISK_OF|CLASSIFIED_AS]->(b)
                WHERE r.load_source = $loader AND r.source_chunk_id IN $sources
                RETURN type(r) AS type, a.entity_id AS subject, b.entity_id AS object,
                       properties(r) AS props
                """, loader=LOAD_SOURCE, sources=sorted(sources)).data()
            stale = [r for r in existing if (r["type"], r["subject"], r["object"]) not in desired]
            if stale:
                (output / "superseded_classification_edges.json").write_text(
                    json.dumps(stale, ensure_ascii=False, indent=2), encoding="utf-8")
                for predicate in ("INDICATES_RISK_OF", "CLASSIFIED_AS"):
                    session.run(f"""
                        UNWIND $rows AS row MATCH (a {{entity_id: row.subject}})
                        -[r:{predicate}]->(b {{entity_id: row.object}})
                        WHERE r.load_source = $loader DELETE r
                        """, rows=[r for r in stale if r["type"] == predicate], loader=LOAD_SOURCE).consume()
            report["superseded_classification_edges"] = len(stale)
            invalid_ids = [r["entity_id"] for r in invalid]
            session.run("""
                MATCH (claim:AdvertisementClaim)-[r]-()
                WHERE claim.entity_id IN $ids AND r.load_source = $loader
                  AND type(r) IN ['CONTAINS_EXPRESSION', 'INDICATES_RISK_OF']
                DELETE r
                """, ids=invalid_ids, loader=LOAD_SOURCE).consume()
            session.run("""
                MATCH (claim:AdvertisementClaim)
                WHERE claim.entity_id IN $ids AND claim.load_source = $loader
                REMOVE claim:AdvertisementClaim
                SET claim:RejectedExtraction,
                    claim.rejection_reason = 'not_an_advertisement_claim'
                """, ids=invalid_ids, loader=LOAD_SOURCE).consume()
            report["rejected_enforcement_claims"] = len(invalid)
            report["load"] = load([output / "extractions.jsonl"], session)
            for predicate in ("GROUNDED_IN", "DEFINED_BY"):
                session.run(f"""
                    UNWIND $rows AS row
                    MATCH (old:LegalProvision {{provision_id: row.old}}),
                          (target:LegalProvision {{provision_id: row.new}})
                    MATCH (source)-[r:{predicate}]->(old)
                    MERGE (source)-[replacement:{predicate}]->(target)
                    SET replacement += properties(r) DELETE r
                    """, rows=redirects).consume()
            session.run("""
                UNWIND $rows AS row MATCH (old:LegalProvision {provision_id: row.old})
                MATCH (:LegalProvision {provision_id: row.new})
                REMOVE old:LegalProvision SET old:RetiredLegalProvision,
                    old.retired_reason = 'chapter_heading', old.replacement_provision_id = row.new
                """, rows=redirects).consume()
            report["graph_loaded"] = True
            report["database"] = "kgeval"
            report["graph_description_claims"] = session.run("""
                MATCH (claim:AdvertisementClaim {claim_source: 'enforcement_description'})
                RETURN count(claim) AS n
                """).single()["n"]
            if report["graph_description_claims"]:
                raise RuntimeError("Unquoted enforcement descriptions remain as advertisement claims")
            report["graph_stale_enforcement_claims"] = session.run("""
                MATCH (claim:AdvertisementClaim)
                WHERE claim.load_source = $loader
                  AND claim.claim_source IN ['enforcement_description', 'enforcement_viltcn']
                  AND claim.source_chunk_id IN $sources
                  AND NOT claim.entity_id IN $desired_claim_ids
                RETURN count(claim) AS n
                """, loader=LOAD_SOURCE, sources=sorted(sources), desired_claim_ids=sorted(desired_claim_ids)).single()["n"]
            if report["graph_stale_enforcement_claims"]:
                raise RuntimeError("Superseded enforcement claims remain in the graph")
            report["graph_rejected_enforcement_claims"] = session.run("""
                MATCH (claim:RejectedExtraction)
                WHERE claim.load_source = $loader
                  AND claim.claim_source IN ['enforcement_description', 'enforcement_viltcn']
                RETURN count(claim) AS n
                """, loader=LOAD_SOURCE).single()["n"]
            report["heading_redirects"] = len(redirects)
            report["cq_rows"] = {}
            cq_dir = ROOT / "data/ontology_validation/ontology_cypher/real_data"
            for pattern in ("rcq_01*.cypher", "rcq_02*.cypher"):
                path = next(cq_dir.glob(pattern))
                rows = session.run(path.read_text(encoding="utf-8")).data()
                report["cq_rows"][path.stem] = len(rows)
                (output / f"{path.stem}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        driver.close()
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
