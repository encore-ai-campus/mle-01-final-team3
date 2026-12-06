"""기존 ViolationType 복합 인덱스를 유일성 제약으로 안전하게 교체한다."""

import argparse
import json

from src.graph_loading.extraction_loader import connect


INDEX_NAME = "violationtype_code_rule_version"
CONSTRAINT_NAME = "violationtype_code_rule_version_unique"
CREATE_INDEX = (f"CREATE INDEX {INDEX_NAME} IF NOT EXISTS "
                "FOR (n:ViolationType) ON (n.code, n.rule_version)")
CREATE_CONSTRAINT = (f"CREATE CONSTRAINT {CONSTRAINT_NAME} IF NOT EXISTS "
                     "FOR (n:ViolationType) REQUIRE (n.code, n.rule_version) IS UNIQUE")


def migrate(session, *, dry_run=False) -> dict:
    """중복·누락을 먼저 검사하고 기존 범위 인덱스만 제약으로 교체한다."""
    constraints = session.run(
        "SHOW CONSTRAINTS YIELD name, type, labelsOrTypes, properties "
        "WHERE 'ViolationType' IN labelsOrTypes RETURN name, type, labelsOrTypes, properties").data()
    indexes = session.run(
        "SHOW INDEXES YIELD name, type, labelsOrTypes, properties "
        "WHERE 'ViolationType' IN labelsOrTypes RETURN name, type, labelsOrTypes, properties").data()
    duplicates = session.run(
        "MATCH (v:ViolationType) WITH v.code AS code, v.rule_version AS rv, count(*) AS n "
        "WHERE n > 1 RETURN count(*) AS n").single()["n"]
    missing = session.run(
        "MATCH (v:ViolationType) WHERE v.code IS NULL OR trim(toString(v.code)) = '' "
        "OR v.rule_version IS NULL OR trim(toString(v.rule_version)) = '' "
        "RETURN count(v) AS n").single()["n"]
    if duplicates or missing:
        raise ValueError(f"ViolationType duplicate groups={duplicates}, missing keys={missing}")
    if any(row["properties"] == ["code", "rule_version"] and
           row["type"] in {"UNIQUENESS", "NODE_PROPERTY_UNIQUENESS", "NODE_KEY"} for row in constraints):
        return {"status": "existing", "duplicate_groups": 0, "missing_keys": 0}
    matching = [row for row in indexes if row["properties"] == ["code", "rule_version"]]
    if matching and (len(matching) != 1 or matching[0]["name"] != INDEX_NAME or
                     matching[0]["type"] != "RANGE"):
        raise ValueError(f"알 수 없는 ViolationType 복합 인덱스: {matching!r}")
    if dry_run:
        return {"status": "ready", "drop_index": bool(matching),
                "duplicate_groups": 0, "missing_keys": 0}
    if matching:
        session.run(f"DROP INDEX {INDEX_NAME} IF EXISTS").consume()
    try:
        session.run(CREATE_CONSTRAINT).consume()
    except Exception:
        if matching:
            session.run(CREATE_INDEX).consume()
        raise
    return {"status": "created", "replaced_index": bool(matching),
            "duplicate_groups": 0, "missing_keys": 0}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("local", "aura"), default="local")
    parser.add_argument("--database", required=True)
    parser.add_argument("--confirm-aura", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.target == "aura" and not args.confirm_aura and not args.dry_run:
        parser.error("Aura 제약 변경에는 --confirm-aura가 필요합니다")
    driver, _ = connect(args.target)
    try:
        with driver.session(database=args.database) as session:
            result = migrate(session, dry_run=args.dry_run)
    finally:
        driver.close()
    print(json.dumps({"target": args.target, "database": args.database, **result}, ensure_ascii=False))


if __name__ == "__main__":
    main()
