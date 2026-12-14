"""Back up and remove only reviewed, still-isolated extraction nodes.

The decision CSV is the source of truth for the reviewed scope. By default this
script checks and writes a backup only; --apply performs one guarded DB write.
"""

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from src.graph_loading.extraction_loader import connect


def decision_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if len(rows) != 416 or any(r["final_decision"] not in {"ALLOW", "EXCLUDE"} for r in rows):
        raise ValueError("expected 416 resolved decision rows")
    excluded = [{"key": r["node_key"], "label": r["label"]} for r in rows
                if r["final_decision"] == "EXCLUDE"]
    if len(excluded) != 259 or len({r["key"] for r in excluded}) != 259:
        raise ValueError("expected 259 unique exclusions")
    return excluded


def active_transactions(session) -> list[dict]:
    return [dict(r) for r in session.run(
        "SHOW TRANSACTIONS YIELD transactionId, currentQuery, status "
        "RETURN transactionId, currentQuery, status")]


def snapshot(session, rows: list[dict]) -> list[dict]:
    keys = [r["key"] for r in rows]
    found = [dict(r) for r in session.run(
        "MATCH (n) WHERE n.entity_id IN $keys AND NOT (n)--() "
        "RETURN n.entity_id AS key, labels(n) AS labels, properties(n) AS props",
        keys=keys)]
    expected = {(r["key"], r["label"]) for r in rows}
    actual = {(r["key"], label) for r in found for label in r["labels"]}
    if len(found) != len(rows) or actual != expected:
        raise ValueError(f"DB differs from review scope: found {len(found)}/{len(rows)} isolated nodes")
    if any(r["props"].get("load_source") != "extraction_loader" for r in found):
        raise ValueError("non-loader node in exclusion set")
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=["local", "aura"], required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--decisions", type=Path, required=True)
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.backup.exists():
        parser.error("backup already exists; choose a new path")
    rows = decision_rows(args.decisions)
    driver, _ = connect(args.target)
    with driver, driver.session(database=args.database) as session:
        txs = active_transactions(session)
        if len(txs) != 1 or not str(txs[0].get("currentQuery", "")).startswith("SHOW TRANSACTIONS"):
            raise RuntimeError(f"other database work is active: {len(txs)} transactions")
        found = snapshot(session, rows)
        args.backup.parent.mkdir(parents=True, exist_ok=True)
        args.backup.write_text(json.dumps({"target": args.target, "database": args.database,
                                           "captured_at": datetime.now(timezone.utc).isoformat(),
                                           "decision_file": str(args.decisions), "nodes": found},
                                          ensure_ascii=False, default=str, indent=2), encoding="utf-8")
        deleted = 0
        if args.apply:
            def delete(tx):
                result = tx.run(
                    "UNWIND $rows AS row MATCH (n) "
                    "WHERE n.entity_id = row.key AND row.label IN labels(n) "
                    "AND n.load_source = 'extraction_loader' AND NOT (n)--() "
                    "DELETE n RETURN count(n) AS deleted", rows=rows).single()["deleted"]
                if result != len(rows):
                    raise ValueError(f"atomic delete did not match all reviewed nodes: {result}/{len(rows)}")
                return result
            deleted = session.execute_write(delete)
    print(json.dumps({"target": args.target, "database": args.database,
                      "backed_up": len(found), "deleted": deleted, "backup": str(args.backup)},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
