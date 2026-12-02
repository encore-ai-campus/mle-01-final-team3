"""실제 적재 그래프(로컬 Neo4j kgeval)의 라벨·관계 개수로 그래프 구조도(Mermaid)를 만든다.

가상 샘플 구조도(output/ontology_diagram.*, 2026-11-26)를 대체한다. 관계 이름·방향은 스키마 설계서 v1.2 §3.4
(= common.RELATION_ENDPOINTS)를 따르고, 개수는 측정 DB 에서 직접 센다.
  실선  = 적재 그래프에 실제로 있는 관계(개수 표시)
  점선  = 스키마에는 있으나 이 그래프에 없는 관계(백엔드 원장 참조, 검증 후 생성, 광고 원문 미적재)
ASSERTS·OBJECT(도메인 노드 ↔ Evidence)는 모든 라벨에 걸리므로 Evidence 노드 설명에 합계로 적는다.

  uv run python scripts/export_graph_structure.py --database kgeval
출력: docs/images/graph_structure_kgeval.mmd, docs/images/graph_structure_kgeval.json
그림(SVG·PNG)은 이 .mmd 를 Mermaid 로 렌더링해 같은 폴더에 둔다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.data_extraction.common import RELATION_ENDPOINTS  # noqa: E402

OUT_DIR = ROOT / "docs" / "images"

GROUPS = {
    "규정·근거": [("ViolationType", "위반 유형"), ("LegalProvision", "법령 조항"), ("LegalDocument", "법령 문서 버전"),
                ("Evidence", "근거"), ("Chunk", "원문 청크"), ("Document", "원문 문서")],
    "제품·원료": [("Company", "업체"), ("Product", "제품"), ("ProductIngredient", "제품 원재료 행"),
                ("Ingredient", "표준·기능성 원료"), ("FunctionalClaim", "인정 기능성"), ("AllowedPhrase", "허용 문구")],
    "광고·사례": [("Advertisement", "광고"), ("AdvertisementClaim", "광고 표현"),
                ("EnforcementAction", "행정처분"), ("Case", "사례집 사례")],
    "심의(백엔드 원장 참조)": [("ReviewRun", "심의 실행"), ("ReviewDecision", "심의 판단"),
                         ("LegalReview", "법무 검토"), ("FollowUpTask", "후속 업무")],
}

# 스키마 v1.2 의 관계(주어, 관계, 목적어). RELATION_ENDPOINTS 와 다른 '구현' 형태(교차 노드·확장 주어)는 여기서 적는다.
SCHEMA_EDGES = [
    ("Company", "MANUFACTURES", "Product"),
    ("Product", "CONTAINS", "ProductIngredient"),
    ("ProductIngredient", "REFERS_TO", "Ingredient"),
    ("Ingredient", "HAS_CLAIM", "FunctionalClaim"),
    ("FunctionalClaim", "ALLOWS", "AllowedPhrase"),
    ("Product", "ADVERTISED_AS", "Advertisement"),
    ("Advertisement", "HAS_CLAIM", "AdvertisementClaim"),
    ("AdvertisementClaim", "INDICATES_RISK_OF", "ViolationType"),
    ("ViolationType", "DEFINED_BY", "LegalProvision"),
    ("LegalProvision", "PART_OF", "LegalDocument"),
    ("EnforcementAction", "ISSUED_FOR", "Company"),
    ("EnforcementAction", "CONTAINS_EXPRESSION", "AdvertisementClaim"),
    ("EnforcementAction", "CLASSIFIED_AS", "ViolationType"),
    ("EnforcementAction", "GROUNDED_IN", "LegalProvision"),
    ("Case", "CONTAINS_EXPRESSION", "AdvertisementClaim"),
    ("Case", "CLASSIFIED_AS", "ViolationType"),
    ("Case", "GROUNDED_IN", "LegalProvision"),
    ("Evidence", "EVIDENCE_FROM", "LegalProvision"),
    ("Evidence", "CITES", "Chunk"),
    ("Document", "HAS_CHUNK", "Chunk"),
    ("Advertisement", "REVIEWED_AS", "ReviewDecision"),
    ("ReviewRun", "PRODUCES", "ReviewDecision"),
    ("ReviewDecision", "ANALYZES", "AdvertisementClaim"),
    ("ReviewDecision", "DETERMINES", "ViolationType"),
    ("ReviewDecision", "SUPPORTED_BY", "Evidence"),
    ("ReviewDecision", "HAS_LEGAL_REVIEW", "LegalReview"),
    ("LegalReview", "REQUIRES_FOLLOW_UP", "FollowUpTask"),
    ("ReviewDecision", "GENERATES_TASK", "FollowUpTask"),
]
AGGREGATED = ("ASSERTS", "OBJECT")
IMPLEMENTATION_ONLY = {"REFERS_TO", "HAS_CHUNK", "CITES"}   # 온톨로지 §5 밖의 그래프 확장 관계


def check_schema_edges() -> list[str]:
    """SCHEMA_EDGES 의 관계 이름이 온톨로지 기준표(RELATION_ENDPOINTS)에 있는지(확장 관계 제외)."""
    return [p for _, p, _ in SCHEMA_EDGES if p not in RELATION_ENDPOINTS and p not in IMPLEMENTATION_ONLY]


def fetch(database: str) -> tuple[dict, dict]:
    from dotenv import dotenv_values
    from neo4j import GraphDatabase
    cfg = {**dotenv_values(ROOT / ".env"), **os.environ}
    driver = GraphDatabase.driver(cfg["NEO4J_LOCAL_URI"], auth=(cfg["NEO4J_LOCAL_USER"], cfg["NEO4J_LOCAL_PASSWORD"]))
    try:
        with driver.session(database=database) as s:
            nodes = {r["l"]: r["c"] for r in s.run("MATCH (n) RETURN labels(n)[0] AS l, count(*) AS c")}
            rels = {(r["a"], r["t"], r["b"]): r["c"] for r in s.run(
                "MATCH (a)-[r]->(b) RETURN labels(a)[0] AS a, type(r) AS t, labels(b)[0] AS b, count(*) AS c")}
    finally:
        driver.close()
    return nodes, rels


def render(nodes: dict, rels: dict, database: str) -> str:
    fmt = lambda n: f"{n:,}"  # noqa: E731
    asserts = sum(c for (_, t, _), c in rels.items() if t == "ASSERTS")
    objects = sum(c for (_, t, _), c in rels.items() if t == "OBJECT")
    lines = ["flowchart LR"]
    for gi, (group, members) in enumerate(GROUPS.items()):
        lines.append(f'  subgraph G{gi}["{group}"]')
        for label, ko in members:
            count = nodes.get(label, 0)
            extra = f"<br/>ASSERTS {fmt(asserts)} · OBJECT {fmt(objects)}" if label == "Evidence" else ""
            body = f"{label}<br/>{ko}<br/>{fmt(count)}개{extra}" if count else f"{label}<br/>{ko}<br/>(미적재)"
            lines.append(f'    {label}["{body}"]')
        lines.append("  end")
    known = set()
    for a, t, b in SCHEMA_EDGES:
        known.add((a, t, b))
        c = rels.get((a, t, b), 0)
        lines.append(f'  {a} -->|"{t} {fmt(c)}"| {b}' if c else f"  {a} -.->|{t}| {b}")
    extra = sorted((k, c) for k, c in rels.items() if k[1] not in AGGREGATED and k not in known)
    for (a, t, b), c in extra:   # 스키마 표에 없는 실제 관계가 생기면 그대로 드러낸다
        lines.append(f'  {a} ==>|"{t} {fmt(c)} (표 밖)"| {b}')
    lines.append("  classDef missing stroke-dasharray: 4 3,color:#777")
    missing = [label for members in GROUPS.values() for label, _ in members if not nodes.get(label)]
    if missing:
        lines.append(f"  class {','.join(missing)} missing")
    header = f"%% 실제 그래프 구조도 — Neo4j DB '{database}', {time.strftime('%Y-%m-%d')} 측정. scripts/export_graph_structure.py 로 생성"
    return header + "\n" + "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--database", default="kgeval")
    args = ap.parse_args()
    bad = check_schema_edges()
    if bad:
        raise SystemExit(f"온톨로지 기준표에 없는 관계: {bad}")
    nodes, rels = fetch(args.database)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "graph_structure_kgeval.mmd").write_text(render(nodes, rels, args.database), encoding="utf-8")
    (OUT_DIR / "graph_structure_kgeval.json").write_text(json.dumps({
        "database": args.database, "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "nodes": dict(sorted(nodes.items(), key=lambda kv: -kv[1])),
        "relationships": [{"from": a, "type": t, "to": b, "count": c}
                          for (a, t, b), c in sorted(rels.items(), key=lambda kv: (kv[0][1], -kv[1]))],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"nodes={sum(nodes.values())} rels={sum(rels.values())} → {OUT_DIR / 'graph_structure_kgeval.mmd'}")


if __name__ == "__main__":
    main()
