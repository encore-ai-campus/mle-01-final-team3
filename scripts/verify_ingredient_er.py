"""원료 매핑 보고서와 Neo4j의 실제 관계·출처를 대조한다."""

import argparse
from collections import Counter
import json
from pathlib import Path

from src.graph_loading.extraction_loader import connect


def verify(session, rows: list[dict]) -> dict:
    if not rows:
        raise ValueError("empty mapping report")
    matched = [{"pi": r["ingredient_occurrence_id"], "ing": r["masters"][0]["ingredient_id"]}
               for r in rows if r["status"] == "matched"]
    negative = [r["ingredient_occurrence_id"] for r in rows if r["status"] != "matched"]

    def count(query: str, **params) -> int:
        return session.run(query, **params).single()["n"]

    result = {
        "report_status": dict(Counter(r["status"] for r in rows)),
        "matched_expected": len(matched),
        "matched_pairs_present": count(
            "UNWIND $pairs AS p MATCH (:ProductIngredient {ingredient_occurrence_id:p.pi})"
            "-[r:REFERS_TO]->(:Ingredient {ingredient_id:p.ing}) RETURN count(r) AS n", pairs=matched),
        "negative_expected": len(negative),
        "negative_linked": count(
            "UNWIND $ids AS id MATCH (:ProductIngredient {ingredient_occurrence_id:id})"
            "-[r:REFERS_TO]->(:Ingredient) RETURN count(r) AS n", ids=negative),
        "duplicate_pi_links": count(
            "MATCH (pi:ProductIngredient)-[r:REFERS_TO]->(:Ingredient) "
            "WITH pi,count(r) AS c WHERE c>1 RETURN count(*) AS n"),
        "untraced_mapping": count(
            'MATCH (pi:ProductIngredient)-[r:REFERS_TO {load_source:"ingredient_mapping"}]->(i:Ingredient) '
            'WHERE NOT EXISTS { MATCH (pi)-[:ASSERTS]->(e:Evidence {evidence_id:r.evidence_id})-[:OBJECT]->(i) '
            'MATCH (e)-[:CITES]->(:Chunk {chunk_id:r.source_chunk_id})<-[:HAS_CHUNK]-(:Document) '
            'MATCH (e)-[:CITES]->(:Chunk {chunk_id:r.master_chunk_id})<-[:HAS_CHUNK]-(:Document) } '
            'RETURN count(r) AS n'),
    }
    result["passed"] = (result["matched_pairs_present"] == result["matched_expected"]
                        and result["negative_linked"] == result["duplicate_pi_links"]
                        == result["untraced_mapping"] == 0)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("local", "aura"), required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.report.read_text(encoding="utf-8").splitlines()]
    driver, _ = connect(args.target)
    try:
        with driver.session(database=args.database) as session:
            result = verify(session, rows)
    finally:
        driver.close()
    payload = {"target": args.target, "database": args.database, **result}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
