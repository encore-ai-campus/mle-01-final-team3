"""Export every real-data CQ result row for read-only source and answer review."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from src.graph_loading.extraction_loader import connect


ROOT = Path(__file__).resolve().parents[1]
QUERY_DIR = ROOT / "data/ontology_validation/ontology_cypher/real_data"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("local", "aura"), required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    from neo4j import READ_ACCESS

    driver, _ = connect(args.target)
    manifest = {"target": args.target, "database": args.database,
                "exported_at": datetime.now(timezone.utc).isoformat(), "queries": []}
    with driver, driver.session(database=args.database, default_access_mode=READ_ACCESS) as session:
        for path in sorted(QUERY_DIR.glob("*.cypher")):
            text = path.read_text(encoding="utf-8")
            query = "\n".join(line for line in text.splitlines()
                              if not line.lstrip().startswith("//"))
            if not query.lstrip().upper().startswith("MATCH "):
                raise ValueError(f"CQ is not a read-only MATCH: {path.name}")
            dest = args.out / f"{path.stem}.jsonl"
            count = 0
            with dest.open("w", encoding="utf-8", newline="\n") as fh:
                for record in session.run(query):
                    fh.write(json.dumps(record.data(), ensure_ascii=False, default=str) + "\n")
                    count += 1
            manifest["queries"].append({"cq": path.stem, "rows": count,
                                        "query_sha256": sha256(path), "result_sha256": sha256(dest),
                                        "file": dest.name})
        manifest["node_count"] = session.run("MATCH (n) RETURN count(n) AS n").single()["n"]
        manifest["relationship_count"] = session.run("MATCH ()-[r]->() RETURN count(r) AS n").single()["n"]
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    print(json.dumps({"target": args.target, "database": args.database,
                      "queries": len(manifest["queries"]),
                      "rows": sum(q["rows"] for q in manifest["queries"]),
                      "node_count": manifest["node_count"],
                      "relationship_count": manifest["relationship_count"],
                      "output": str(args.out)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
