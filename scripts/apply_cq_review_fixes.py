"""Back up and remove the graph items the CQ review found wrong (2026-12-14).

- CQ12: three PART_OF Evidence nodes that tie a 시행령 [별표 1] "제2조" line to
  수입식품안전관리 특별법 (law name carried over from the line above).
- CQ05b: three candidate HAS_CLAIM relations, their Evidence, and the five
  entities in docs/evidence/cq_review_exclusions_2026-12-14.csv that are left
  with no other connection.

Default: verify the exact scope and write a backup only. --apply performs one
transaction that deletes only that scope. Aura additionally needs --confirm-aura.
"""

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from src.graph_loading.extraction_loader import connect

ROOT = Path(__file__).resolve().parents[1]
EXCLUSIONS = ROOT / "docs/evidence/cq_review_exclusions_2026-12-14.csv"
PART_OF_EVIDENCE = [
    "ev:rel:part_of:f32c7bd98edadb61:PG015:S0025:c04",
    "ev:rel:part_of:f32c7bd98edadb61:PG076:S0204:c04",
    "ev:rel:part_of:fdb75433e5ba9e14:PG011:S0054:c04",
]
HAS_CLAIM = [
    "rel:has_claim:b0936351581da6bb:PG003:S0032:01",
    "rel:has_claim:fc1959b68d6d1e90:PG045:S0114:02",
    "rel:has_claim:fc1959b68d6d1e90:PG045:S0114:03",
]


def entity_keys() -> list[str]:
    with EXCLUSIONS.open(encoding="utf-8-sig", newline="") as fh:
        return [r["node_key"] for r in csv.DictReader(fh) if r["final_decision"] == "EXCLUDE"]


def snapshot(session) -> dict:
    claim_evidence = [f"ev:{rid}" for rid in HAS_CLAIM]
    evidence_ids = PART_OF_EVIDENCE + claim_evidence
    entities = entity_keys()
    evidence = [dict(r) for r in session.run(
        "MATCH (e:Evidence) WHERE e.evidence_id IN $ids "
        "OPTIONAL MATCH (e)-[x]-(m) "
        "RETURN e.evidence_id AS id, properties(e) AS props, "
        "collect({type: type(x), out: startNode(x) = e, other: coalesce(m.entity_id, m.chunk_id)}) AS edges",
        ids=evidence_ids)]
    claims = [dict(r) for r in session.run(
        "MATCH (i)-[r:HAS_CLAIM]->(f) WHERE r.relationship_id IN $ids "
        "RETURN r.relationship_id AS id, i.entity_id AS start, f.entity_id AS end, properties(r) AS props",
        ids=HAS_CLAIM)]
    nodes = [dict(r) for r in session.run(
        "MATCH (n) WHERE n.entity_id IN $keys OPTIONAL MATCH (n)-[x]-(m) "
        "RETURN n.entity_id AS id, labels(n) AS labels, properties(n) AS props, "
        "collect({type: type(x), other: coalesce(m.evidence_id, m.entity_id, m.chunk_id)}) AS edges",
        keys=entities)]
    # Every other connection of the five entities must be one of the reviewed claims or their Evidence.
    allowed = set(evidence_ids) | set(entities)
    for node in nodes:
        stray = [e for e in node["edges"] if e["type"] and e["other"] not in allowed]
        if stray:
            raise ValueError(f"{node['id']} has connections outside the reviewed scope: {stray}")
    if len(evidence) != 6 or len(claims) != 3 or len(nodes) != 5:
        raise ValueError(f"scope differs: evidence {len(evidence)}/6, claims {len(claims)}/3, nodes {len(nodes)}/5")
    return {"evidence": evidence, "has_claim": claims, "entities": nodes}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--target", choices=("local", "aura"), required=True)
    ap.add_argument("--database", required=True)
    ap.add_argument("--backup", type=Path, required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--confirm-aura", action="store_true")
    args = ap.parse_args()
    if args.apply and args.target == "aura" and not args.confirm_aura:
        raise SystemExit("Aura 변경은 --confirm-aura 가 필요합니다(사용자 승인 후).")
    driver, _ = connect(args.target)
    with driver, driver.session(database=args.database) as session:
        others = [dict(r) for r in session.run(
            "SHOW TRANSACTIONS YIELD transactionId, currentQuery "
            "WHERE NOT currentQuery STARTS WITH 'SHOW TRANSACTIONS' RETURN transactionId, currentQuery")]
        if others:
            raise SystemExit(f"다른 트랜잭션이 실행 중이라 중단합니다: {others}")
        scope = snapshot(session)
        args.backup.parent.mkdir(parents=True, exist_ok=True)
        if args.backup.exists():
            raise SystemExit(f"백업 파일이 이미 있습니다: {args.backup}")
        args.backup.write_text(json.dumps({"target": args.target, "database": args.database,
                                           "taken_at": datetime.now(timezone.utc).isoformat(), **scope},
                                          ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        result = {"backup": str(args.backup), "evidence": 6, "has_claim": 3, "entities": 5, "applied": False}
        if args.apply:
            def work(tx):
                tx.run("MATCH ()-[r:HAS_CLAIM]->() WHERE r.relationship_id IN $ids DELETE r", ids=HAS_CLAIM)
                ev = tx.run("MATCH (e:Evidence) WHERE e.evidence_id IN $ids DETACH DELETE e RETURN count(*) AS n",
                            ids=PART_OF_EVIDENCE + [f"ev:{rid}" for rid in HAS_CLAIM]).single()["n"]
                ns = tx.run("MATCH (n) WHERE n.entity_id IN $keys AND NOT (n)--() DELETE n RETURN count(*) AS n",
                            keys=entity_keys()).single()["n"]
                if ev != 6 or ns != 5:
                    raise ValueError(f"unexpected delete counts: evidence {ev}, entities {ns}")
                return ev, ns
            session.execute_write(work)
            left = session.run(
                "MATCH (n) WHERE n.entity_id IN $keys OR n.evidence_id IN $ids RETURN count(n) AS n",
                keys=entity_keys(), ids=PART_OF_EVIDENCE + [f"ev:{rid}" for rid in HAS_CLAIM]).single()["n"]
            result.update(applied=True, remaining=left)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
