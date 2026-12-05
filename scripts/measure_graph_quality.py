"""그래프 품질·성능 측정: 고립 노드, 출처 추적률, 실데이터 CQ, PROFILE·지연시간.

대상: --target local(NEO4J_LOCAL_*, 기본 DB kgeval) 또는 aura(NEO4J_*, 기본 DB는 .env 의 NEO4J_DATABASE).
  읽기 전용 조회만 한다. aura 는 팀 공용 인스턴스이므로 성능 측정(PROFILE·반복 실행)을 기본으로 건너뛴다.
출력: data/data_evaluation/graph_eval/graph_quality_report.json (+ PROFILE 계획 cq_profile_plans.md)
  로컬 kgeval 외의 대상은 파일명 뒤에 _<target>_<database> 를 붙여 기존 보고서를 덮어쓰지 않는다.

지표
- 노드·관계 수(라벨·타입별), 제약·인덱스 목록(SHOW CONSTRAINTS/INDEXES).
- 고립 노드: 관계가 하나도 없는 노드(라벨별). 출처용 Document·Chunk 도 포함해 센다.
- 출처 추적률
  * 관계: 도메인 관계 중 source_chunk_id 가 실제 Chunk 노드로 되찾아지는 비율
  * 노드: 도메인 노드 중 (노드·관계의 source_chunk_id, ASSERTS/OBJECT/EVIDENCE_FROM→Evidence→CITES) 로 Chunk 에 닿는 비율
  * Evidence: CITES→Chunk 가 있는 비율, Chunk: Document-HAS_CHUNK 가 있는 비율
  * 법령 근거: 법령·고시 Chunk 중 law_name·effective_from 이 채워진 비율
- 실데이터 CQ: data/ontology_validation/ontology_cypher/real_data/*.cypher. 각 질의를 PROFILE 로 1회(db hits·행 수·계획),
  이어서 --repeat 회 실행해 지연시간 중앙값·p95(서버 result_available_after+consumed_after, 클라이언트 왕복).
  --skip-perf 이면 각 질의를 한 번만 실행해 행 수·PASS 여부·표본 행만 기록한다(db hits·지연시간·PROFILE 계획 없음).

예시:
  uv run python scripts/measure_graph_quality.py --database kgeval --repeat 20
  uv run python scripts/measure_graph_quality.py --target aura                 # 품질 지표 + CQ 행 수만
  uv run python scripts/measure_graph_quality.py --target local --database core --skip-perf
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
REAL_CQ_DIR = ROOT / "data" / "ontology_validation" / "ontology_cypher" / "real_data"
OUT_DIR = ROOT / "data" / "data_evaluation" / "graph_eval"
SOURCE_LABELS = ("Document", "Chunk", "Evidence")
TRACE_RELS = ("HAS_CHUNK", "CHILD_OF", "ASSERTS", "OBJECT", "CITES", "EVIDENCE_FROM")


def _plan_totals(plan) -> tuple[int, int]:
    hits = plan.get("dbHits", 0) if isinstance(plan, dict) else 0
    rows = plan.get("rows", 0) if isinstance(plan, dict) else 0
    for child in (plan.get("children") or []) if isinstance(plan, dict) else []:
        h, _ = _plan_totals(child)
        hits += h
    return hits, rows


def _plan_text(plan, depth: int = 0) -> list[str]:
    if not isinstance(plan, dict):
        return []
    args = plan.get("args") or {}
    detail = args.get("Details") or args.get("details") or ""
    line = f"{'  ' * depth}{plan.get('operatorType')}  rows={plan.get('rows')} dbHits={plan.get('dbHits')}  {detail}"
    out = [line]
    for child in plan.get("children") or []:
        out += _plan_text(child, depth + 1)
    return out


def scalar(session, query: str, **params):
    return session.run(query, **params).single()[0]


def measure(session, repeat: int, perf: bool = True) -> dict:
    """perf=False 면 CQ 를 한 번씩만 실행한다(PROFILE·반복 지연 측정 없음, _plans 는 빈 목록)."""
    report: dict = {}
    report["nodes_by_label"] = {r["l"]: r["c"] for r in session.run(
        "MATCH (n) RETURN labels(n)[0] AS l, count(*) AS c ORDER BY c DESC")}
    report["relationships_by_type"] = {r["t"]: r["c"] for r in session.run(
        "MATCH ()-[r]->() RETURN type(r) AS t, count(*) AS c ORDER BY c DESC")}
    report["constraints"] = [r["name"] for r in session.run("SHOW CONSTRAINTS YIELD name RETURN name ORDER BY name")]
    report["indexes"] = [f"{r['name']} ({r['type']})" for r in session.run(
        "SHOW INDEXES YIELD name, type RETURN name, type ORDER BY name")]

    total_nodes = sum(report["nodes_by_label"].values())
    iso = {r["l"]: r["c"] for r in session.run(
        "MATCH (n) WHERE NOT (n)--() RETURN labels(n)[0] AS l, count(*) AS c ORDER BY c DESC")}
    report["isolated_nodes"] = {"total": sum(iso.values()), "rate": round(sum(iso.values()) / total_nodes, 4) if total_nodes else None,
                                "by_label": iso}

    domain_rel_filter = "NOT type(r) IN $trace"
    n_rel = scalar(session, f"MATCH ()-[r]->() WHERE {domain_rel_filter} RETURN count(r)", trace=list(TRACE_RELS))
    n_rel_ok = scalar(session, f"""
        MATCH ()-[r]->() WHERE {domain_rel_filter} AND r.source_chunk_id IS NOT NULL
        AND EXISTS {{ MATCH (c:Chunk {{chunk_id: r.source_chunk_id}}) }}
        RETURN count(r)""", trace=list(TRACE_RELS))
    n_node = scalar(session, "MATCH (n) WHERE NONE(l IN labels(n) WHERE l IN $src) RETURN count(n)", src=list(SOURCE_LABELS))
    n_node_ok = scalar(session, """
        MATCH (n) WHERE NONE(l IN labels(n) WHERE l IN $src)
        AND ( EXISTS { MATCH (n)-[r]-() WHERE r.source_chunk_id IS NOT NULL
                       AND EXISTS { MATCH (:Chunk {chunk_id: r.source_chunk_id}) } }
           OR EXISTS { MATCH (n)-[:ASSERTS]->(:Evidence)-[:CITES]->(:Chunk) }
           OR EXISTS { MATCH (:Evidence)-[:OBJECT]->(n) }
           OR EXISTS { MATCH (n)<-[:EVIDENCE_FROM]-(:Evidence)-[:CITES]->(:Chunk) }
           OR (n.source_chunk_id IS NOT NULL AND EXISTS { MATCH (:Chunk {chunk_id: n.source_chunk_id}) }) )
        RETURN count(n)""", src=list(SOURCE_LABELS))
    untraced = {r["l"]: r["c"] for r in session.run("""
        MATCH (n) WHERE NONE(l IN labels(n) WHERE l IN $src)
        AND NOT ( EXISTS { MATCH (n)-[r]-() WHERE r.source_chunk_id IS NOT NULL
                           AND EXISTS { MATCH (:Chunk {chunk_id: r.source_chunk_id}) } }
               OR EXISTS { MATCH (n)-[:ASSERTS]->(:Evidence)-[:CITES]->(:Chunk) }
               OR EXISTS { MATCH (:Evidence)-[:OBJECT]->(n) }
               OR EXISTS { MATCH (n)<-[:EVIDENCE_FROM]-(:Evidence)-[:CITES]->(:Chunk) }
               OR (n.source_chunk_id IS NOT NULL AND EXISTS { MATCH (:Chunk {chunk_id: n.source_chunk_id}) }) )
        RETURN labels(n)[0] AS l, count(*) AS c ORDER BY c DESC""", src=list(SOURCE_LABELS))}
    n_ev = scalar(session, "MATCH (e:Evidence) RETURN count(e)")
    n_ev_ok = scalar(session, "MATCH (e:Evidence) WHERE EXISTS { MATCH (e)-[:CITES]->(:Chunk) } RETURN count(e)")
    n_chunk = scalar(session, "MATCH (c:Chunk) RETURN count(c)")
    n_chunk_ok = scalar(session, "MATCH (c:Chunk) WHERE EXISTS { MATCH (:Document)-[:HAS_CHUNK]->(c) } RETURN count(c)")
    n_legal = scalar(session, "MATCH (c:Chunk) WHERE c.law_name IS NOT NULL RETURN count(c)")
    n_legal_eff = scalar(session, "MATCH (c:Chunk) WHERE c.law_name IS NOT NULL AND c.effective_from IS NOT NULL RETURN count(c)")
    rate = lambda a, b: round(a / b, 4) if b else None  # noqa: E731
    report["traceability"] = {
        "domain_relationships": n_rel, "domain_relationships_traced": n_rel_ok, "relationship_rate": rate(n_rel_ok, n_rel),
        "domain_nodes": n_node, "domain_nodes_traced": n_node_ok, "node_rate": rate(n_node_ok, n_node),
        "untraced_nodes_by_label": untraced,
        "evidence": n_ev, "evidence_cites_chunk_rate": rate(n_ev_ok, n_ev),
        "chunks": n_chunk, "chunk_has_document_rate": rate(n_chunk_ok, n_chunk),
        "legal_chunks": n_legal, "legal_chunk_effective_from_rate": rate(n_legal_eff, n_legal),
    }

    cq = []
    plans: list[str] = []
    for path in sorted(REAL_CQ_DIR.glob("*.cypher")):
        text = path.read_text(encoding="utf-8")
        question = text.splitlines()[0].lstrip("/ ").strip()
        query = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
        sample = [dict(r) for r in session.run(query + "\nLIMIT 3")] if "LIMIT" not in query.upper() else []
        sample_rows = json.loads(json.dumps(sample[:3], ensure_ascii=False, default=str))
        if not perf:
            rows = len(list(session.run(query)))
            cq.append({"cq": path.stem, "question": question, "rows": rows, "status": "PASS" if rows else "NO_DATA",
                       "sample_rows": sample_rows})
            continue
        prof = session.run("PROFILE " + query)
        rows = len(list(prof))
        summary = prof.consume()
        hits, _ = _plan_totals(summary.profile)
        plans.append(f"### {path.name} — {question}\n" + "\n".join(_plan_text(summary.profile)))
        server_ms, client_ms = [], []
        for _ in range(repeat):
            t0 = time.perf_counter()
            res = session.run(query)
            list(res)
            s = res.consume()
            client_ms.append((time.perf_counter() - t0) * 1000)
            server_ms.append((s.result_available_after or 0) + (s.result_consumed_after or 0))
        cq.append({"cq": path.stem, "question": question, "rows": rows, "status": "PASS" if rows else "NO_DATA",
                   "db_hits": hits,
                   "server_ms_median": statistics.median(server_ms), "server_ms_p95": sorted(server_ms)[int(0.95 * (len(server_ms) - 1))],
                   "client_ms_median": round(statistics.median(client_ms), 1),
                   "sample_rows": sample_rows})
    report["real_data_cq"] = cq
    report["_plans"] = plans
    return report


def output_paths(target: str, database: str) -> tuple[Path, Path]:
    """로컬 kgeval 은 기존 파일명을 유지하고, 그 밖의 대상은 접미사를 붙여 서로 덮어쓰지 않는다."""
    suffix = "" if (target, database) == ("local", "kgeval") else f"_{target}_{database}"
    return OUT_DIR / f"graph_quality_report{suffix}.json", OUT_DIR / f"cq_profile_plans{suffix}.md"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--target", choices=("local", "aura"), default="local")
    ap.add_argument("--database", help="기본: local 은 kgeval, aura 는 .env 의 NEO4J_DATABASE")
    ap.add_argument("--repeat", type=int, default=20)
    ap.add_argument("--skip-perf", action=argparse.BooleanOptionalAction, default=None,
                    help="PROFILE·반복 실행 생략(기본: aura 는 생략, local 은 측정). aura 에서 측정하려면 --no-skip-perf")
    args = ap.parse_args(argv)
    if args.skip_perf is None:
        args.skip_perf = args.target == "aura"
    return args


def main() -> None:
    args = parse_args()
    from src.graph_loading.extraction_loader import connect
    driver, default_db = connect(args.target)
    database = args.database or ("kgeval" if args.target == "local" else default_db)
    try:
        with driver.session(database=database) as session:
            version = session.run("CALL dbms.components() YIELD versions RETURN versions[0]").single()[0]
            report = measure(session, args.repeat, perf=not args.skip_perf)
    finally:
        driver.close()
    report = {"target": args.target, "database": database, "neo4j_version": version,
              "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
              "perf_measured": not args.skip_perf, "repeat": None if args.skip_perf else args.repeat, **report}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report_path, plans_path = output_paths(args.target, database)
    plans = report.pop("_plans")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if plans:
        plans_path.write_text("# 실데이터 CQ PROFILE 계획\n\n" + "\n\n".join(f"```text\n{p}\n```" for p in plans),
                              encoding="utf-8")
    view = {k: v for k, v in report.items() if k not in ("indexes", "constraints")}
    for c in view["real_data_cq"]:
        c.pop("sample_rows", None)
    print(json.dumps(view, ensure_ascii=False, indent=1, default=str))
    print(f"보고서 저장: {report_path}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
