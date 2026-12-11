"""Neo4j 반복 적재 스냅샷 저장·비교.

예시:
  python -m scripts.graph_load_snapshot snapshot --database core --output output/graph_load_first.json
  python -m scripts.graph_load_snapshot snapshot --database core --output output/graph_load_second.json
  python -m scripts.graph_load_snapshot compare --before output/graph_load_first.json --after output/graph_load_second.json

관계 MERGE는 relationship_id가 아닌 (시작 노드, 관계 타입, 끝 노드)를 기준으로 한다.
동일 쌍의 추출 관계 여러 건은 그래프에서 하나가 되고, 속성은 나중 행이 갱신한다.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from src.graph_loading.extraction_loader import LABEL_KEYS, connect


QUERIES = {
    "nodes_by_label": "MATCH (n) UNWIND labels(n) AS l RETURN l, count(*) AS n ORDER BY l",
    "relationships_by_type": "MATCH ()-[r]->() RETURN type(r) AS t, count(*) AS n ORDER BY t",
    "violation_type_duplicate_keys": (
        "MATCH (v:ViolationType) WITH v.code AS c, v.rule_version AS rv, count(*) AS n "
        "WHERE n > 1 RETURN c, rv, n ORDER BY c, rv"
    ),
    "duplicate_relationship_pairs": (
        "MATCH (a)-[r]->(b) WITH a, b, type(r) AS t, count(r) AS n "
        "WHERE n > 1 RETURN t, count(*) AS dup ORDER BY t"
    ),
    "provision_source_mismatches": (
        "MATCH (p:LegalProvision) "
        "WHERE p.source_chunk_id IS NULL OR p.provision_id IS NULL "
        "OR p.source_chunk_id <> p.provision_id RETURN count(p) AS n"
    ),
    "legal_document_source_mismatches": (
        "MATCH (d:LegalDocument) "
        "WHERE d.source_document_id IS NULL OR d.source_document_id <> d.source_id "
        "RETURN count(d) AS n"
    ),
    "seed_violation_type_overwrites": (
        # 시드 노드(in_backend_codes 있음)에 추출 로더 속성이 남아 있으면 덮어쓴 것이다
        "MATCH (v:ViolationType) WHERE v.in_backend_codes IS NOT NULL "
        "AND (v.load_source IS NOT NULL OR v.entity_id IS NOT NULL OR v.name = v.code) "
        "RETURN count(v) AS n"
    ),
    "defined_by": (
        "MATCH (v:ViolationType)-[:DEFINED_BY]->(p:LegalProvision) "
        "RETURN count(DISTINCT v) AS types, count(*) AS links"
    ),
    "paired_provisions": (
        "MATCH (v:ViolationType)-[:DEFINED_BY]->(o:LegalProvision) "
        "WHERE coalesce(v.status, 'active') = 'active' AND o.source_chunk_id IS NOT NULL "
        "WITH o.source_chunk_id AS origin, collect(DISTINCT v) AS types "
        "WHERE size(types) = 1 UNWIND types AS v "
        "MATCH (v)-[:DEFINED_BY]->(p:LegalProvision) "
        "WHERE p.source_chunk_id IS NOT NULL AND p.source_chunk_id <> origin "
        "RETURN count(DISTINCT [origin, v.code, p.source_chunk_id]) AS n"
    ),
    "untraced_evidence": (
        "MATCH (e:Evidence) WHERE NOT (e)-[:CITES]->(:Chunk)<-[:HAS_CHUNK]-(:Document) "
        "RETURN count(e) AS n"
    ),
    "orphan_nodes_by_label": (
        "MATCH (n) WHERE NOT (n)--() UNWIND labels(n) AS l "
        "RETURN l, count(*) AS n ORDER BY l"
    ),
    "chunk_without_document": (
        "MATCH (c:Chunk) WHERE NOT (:Document)-[:HAS_CHUNK]->(c) RETURN count(c) AS n"
    ),
    "provision_without_chunk": (
        "MATCH (p:LegalProvision) OPTIONAL MATCH (c:Chunk {chunk_id: p.source_chunk_id}) "
        "WITH p,c WHERE c IS NULL RETURN count(p) AS n"
    ),
}

FIELDS = (*QUERIES, "required_key_missing_by_label")

# GraphRAG 짝 조항 수. 위반 유형 기준표(시드, scripts/load_violation_type_seed_to_neo4j.py)로 정해진다.
# 2026-12-11 확정: 시드 31개 코드 기준 32쌍. 기준표를 바꾸면 이 값도 함께 고친다.
EXPECTED_PAIRS = 32


def collect_snapshot(session) -> dict:
    """DB의 실제 노드·관계 및 무결성 지표를 한 번씩 조회한다."""
    rows = {name: [dict(row) for row in session.run(query)] for name, query in QUERIES.items()}
    missing_keys = {}
    for label, keys in LABEL_KEYS.items():
        checks = " OR ".join(f"n.{key} IS NULL OR trim(toString(n.{key})) = ''" for key in keys)
        missing_keys[label] = next(iter(session.run(
            f"MATCH (n:{label}) WHERE {checks} RETURN count(n) AS missing"
        )))["missing"]
    return {
        "nodes_by_label": {row["l"]: row["n"] for row in rows["nodes_by_label"]},
        "relationships_by_type": {row["t"]: row["n"] for row in rows["relationships_by_type"]},
        "violation_type_duplicate_keys": rows["violation_type_duplicate_keys"],
        "duplicate_relationship_pairs": rows["duplicate_relationship_pairs"],
        "provision_source_mismatches": rows["provision_source_mismatches"][0]["n"],
        "legal_document_source_mismatches": rows["legal_document_source_mismatches"][0]["n"],
        "seed_violation_type_overwrites": rows["seed_violation_type_overwrites"][0]["n"],
        "defined_by": rows["defined_by"][0],
        "paired_provisions": rows["paired_provisions"][0]["n"],
        "untraced_evidence": rows["untraced_evidence"][0]["n"],
        "required_key_missing_by_label": missing_keys,
        "orphan_nodes_by_label": {row["l"]: row["n"] for row in rows["orphan_nodes_by_label"]},
        "chunk_without_document": rows["chunk_without_document"][0]["n"],
        "provision_without_chunk": rows["provision_without_chunk"][0]["n"],
    }


def compare_snapshots(before: dict, after: dict, expected_pairs: int | None = EXPECTED_PAIRS) -> list[str]:
    """변동 및 각 스냅샷의 기대값 위반을 사람이 읽을 수 있게 반환한다.

    짝 조항 수는 각 스냅샷에서 expected_pairs(기본 EXPECTED_PAIRS)와 정확히 같아야 한다.
    expected_pairs=None이면 고정값 없이 1쌍 이상인지만 본다(전후 동일 여부는 FIELDS 비교가 확인).
    """
    problems = []
    if before.get("database") != after.get("database"):
        problems.append(f"database: {before.get('database')!r} -> {after.get('database')!r}")
    for field in FIELDS:
        if field not in before or field not in after:
            problems.append(f"{field}: 스냅샷 필드 누락")
            continue
        old, new = before[field], after[field]
        if isinstance(old, dict) and isinstance(new, dict):
            for key in sorted(old.keys() | new.keys()):
                if old.get(key, 0) != new.get(key, 0):
                    problems.append(f"{field}.{key}: {old.get(key, 0)} -> {new.get(key, 0)}")
        elif old != new:
            problems.append(f"{field}: {old!r} -> {new!r}")
    for name, snapshot in (("before", before), ("after", after)):
        for field in ("violation_type_duplicate_keys", "duplicate_relationship_pairs",
                      "provision_source_mismatches", "legal_document_source_mismatches",
                      "seed_violation_type_overwrites", "untraced_evidence"):
            if snapshot.get(field):
                problems.append(f"{name}.{field}: 0/빈 목록이어야 함; 실제 {snapshot[field]!r}")
        for label, count in snapshot.get("required_key_missing_by_label", {}).items():
            if count:
                problems.append(f"{name}.required_key_missing_by_label.{label}: 0이어야 함; 실제 {count}")
        for field in ("chunk_without_document", "provision_without_chunk"):
            if snapshot.get(field):
                problems.append(f"{name}.{field}: 0이어야 함; 실제 {snapshot[field]}")
        pairs = snapshot.get("paired_provisions")
        if expected_pairs is not None:
            if pairs != expected_pairs:
                problems.append(f"{name}.paired_provisions: 기대 {expected_pairs}, 실제 {pairs!r}")
        elif not isinstance(pairs, int) or pairs < 1:
            problems.append(f"{name}.paired_provisions: 1쌍 이상이어야 함; 실제 {pairs!r}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    snap = sub.add_parser("snapshot", help="DB 상태를 JSON으로 저장")
    snap.add_argument("--target", choices=("local", "aura"), default="local")
    snap.add_argument("--database", default="core")
    snap.add_argument("--output", type=Path, required=True)
    comp = sub.add_parser("compare", help="두 JSON 스냅샷 비교")
    comp.add_argument("--before", type=Path, required=True)
    comp.add_argument("--after", type=Path, required=True)
    comp.add_argument("--expected-pairs", type=int, default=EXPECTED_PAIRS,
                      help=f"짝 조항 기대값(기본 {EXPECTED_PAIRS}). 0이면 고정하지 않고 1쌍 이상만 확인")
    args = parser.parse_args()

    if args.action == "snapshot":
        driver, _ = connect(args.target)
        try:
            with driver.session(database=args.database) as session:
                data = collect_snapshot(session)
        finally:
            driver.close()
        payload = {"target": args.target, "database": args.database,
                   "captured_at": datetime.now(timezone.utc).isoformat(), **data}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"스냅샷 저장: {args.output}")
        return 0

    before = json.loads(args.before.read_text(encoding="utf-8"))
    after = json.loads(args.after.read_text(encoding="utf-8"))
    problems = compare_snapshots(before, after, args.expected_pairs or None)
    if problems:
        print("반복 적재 검증 실패:")
        for problem in problems:
            print(f"- {problem}")
        return 1
    print("반복 적재 검증 통과: 모든 DB 집계 동일, 무결성 기대값 충족")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
