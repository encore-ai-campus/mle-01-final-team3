"""Execute separated Neo4j fixture and CQ Cypher files, then save query evidence.

로컬 Neo4j 전용. 픽스처를 넣었다 지우므로 팀 공용 Aura(NEO4J_URI/NEO4J_USERNAME)에서 돌리지 않는다.
접속 정보는 .env 의 NEO4J_LOCAL_* 만 읽는다:
  NEO4J_LOCAL_URI=bolt://localhost:7687
  NEO4J_LOCAL_USER=neo4j
  NEO4J_LOCAL_PASSWORD=...
  NEO4J_LOCAL_DATABASE=neo4j   # 선택
Cypher 파일: data/ontology_validation/ontology_cypher/
"""
from __future__ import annotations

import csv
import html
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values
from neo4j import GraphDatabase

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.data_extraction import normalization as N  # noqa: E402
from src.data_extraction import provision_index as PI  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "ontology_validation"
QUERIES = DATA / "ontology_cypher"
OUT = ROOT / "output" / "ontology_validation"
LAW_PATH = ROOT / "data" / "data_parsing" / "law" / "식품등의표시광고에관한법률_본문.json"
# PROFILE 증빙은 output/(gitignore) 밖, 실데이터 CQ PROFILE 과 같은 폴더에 둔다
PROFILE_OUT = ROOT / "data" / "data_evaluation" / "graph_eval" / "fixture_cq_profile_plans.md"


def read_cypher(name: str) -> str:
    return (QUERIES / name).read_text(encoding="utf-8")


def _citation_key(law_name: str, mapping: dict, item: int) -> str:
    return N.citation_key({"law_name": law_name, "law_name_trusted": True, "article": mapping["article"],
                           "paragraph": mapping["paragraph"], "item": item})


def _provision_id(law_name: str, mapping: dict, item: int, source_id: str) -> str:
    """스키마 v1.1 provision_id(document_id:chunk_id). 추출 파이프라인과 같은 조항 색인으로 원문 청크를 찾는다."""
    hit = PI.resolve(_citation_key(law_name, mapping, item))
    if not hit or hit["document_id"] != source_id:
        raise ValueError(f"법 제{mapping['article']}조제{mapping['paragraph']}항제{item}호의 원문 청크를 "
                         f"조항 색인({PI.INDEX_PATH.name})에서 찾지 못했습니다: {hit}")
    return hit["provision_id"]


def law_rows() -> tuple[dict, list[dict]]:
    law = json.loads(LAW_PATH.read_text(encoding="utf-8"))["법령"]
    mapping = json.loads((DATA / "law_violation_mapping.json").read_text(encoding="utf-8"))
    article = next(x for x in law["조문"]["조문단위"] if x.get("조문번호") == str(mapping["article"]) and "항" in x)
    paragraph = next(x for x in article["항"] if x.get("항번호") == "①")
    source_id = mapping["law"]["source_document_id"]
    source_path = mapping["law"]["source_path"]
    rows = []
    clauses = paragraph.get("호", [])
    code_system = mapping["code_system"]
    # 스키마 v1.1: ViolationType 식별 = 코드 + 버전(rule_version). 버전은 시행령 별표1 개정일 기준.
    rule_version = f"시행령 별표1({mapping['decree']['amended']})" if mapping.get("decree", {}).get("amended") else "시행령 별표1"
    # ViolationType 키 = 고시 별표1 호-목 코드. 여러 코드가 같은 법 호(law_item)를 DEFINED_BY로 공유할 수 있다.
    law_name = N.canonical_law_name(mapping["law"]["title"])
    for entry in mapping["violation_codes"]:
        item = entry["law_item"]
        if item < 1 or item > len(clauses):
            raise ValueError(f"Mapped law item is missing from source: {item}")
        clause = clauses[item - 1]
        text = clause.get("호내용", "").strip()
        code = entry["violation_code"]
        rows.append({
            "provision": {"provision_id": _provision_id(law_name, mapping, item, source_id),
                          "citation_key": _citation_key(law_name, mapping, item), "article": mapping["article"],
                          "paragraph": mapping["paragraph"], "item": item, "text": text,
                          "effective_from": law["기본정보"]["시행일자"], "data_status": "실제 법령 원문"},
            "violation": {"code": code, "rule_version": rule_version, "name": entry["name"], "code_system": code_system,
                          "law_item": item, "mok": entry.get("mok"), "basis": entry.get("basis"),
                          "status": entry.get("status", "active"), "deprecated_at": entry.get("deprecated_at"),
                          "detail_status": entry.get("detail_status", "확정"),
                          "data_status": "시행령 별표1 호-목 기준 분류(백엔드 부록 D)"},
            "evidence": {"evidence_id": f"EV-{code}", "source_id": source_id,
                         "source_path": source_path, "locator": f"제{mapping['article']}조제{mapping['paragraph']}항제{item}호",
                         "source_span": f"조문 > 제{mapping['article']}조 > 제{mapping['paragraph']}항 > 제{item}호", "quote": text,
                         "review_status": "원문 JSON 대조", "assertion_type": "법령 규칙"},
        })
    meta = law["기본정보"]
    law_node = {"source_id": source_id, "title": meta["법령명_한글"], "document_type": "법률",
                "promulgation_no": f"법률 제{meta['공포번호']}호", "promulgated_at": meta["공포일자"],
                "effective_from": meta["시행일자"], "source_path": source_path, "data_status": "실제 법령 원문"}
    return {"source_id": source_id, "law": law_node, "rows": rows}, law


def encode_value(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return "" if value is None else str(value)


def execute() -> dict:
    cfg = {**dotenv_values(ROOT / ".env"), **os.environ}
    required = ["NEO4J_LOCAL_URI", "NEO4J_LOCAL_USER", "NEO4J_LOCAL_PASSWORD"]
    missing = [key for key in required if not cfg.get(key)]
    if missing:
        raise SystemExit(f"로컬 Neo4j 환경변수 누락: {', '.join(missing)} (팀 Aura 키 NEO4J_* 는 사용하지 않음)")
    fixture = json.loads((DATA / "sample_fixture.json").read_text(encoding="utf-8"))
    legal_params, law = law_rows()
    OUT.mkdir(parents=True, exist_ok=True)
    driver = GraphDatabase.driver(cfg["NEO4J_LOCAL_URI"], auth=(cfg["NEO4J_LOCAL_USER"], cfg["NEO4J_LOCAL_PASSWORD"]))
    try:
        driver.verify_connectivity()
        with driver.session(database=cfg.get("NEO4J_LOCAL_DATABASE") or None) as session:
            version = session.run(read_cypher("server_version.cypher")).single(strict=True)["version"]
            before = session.run(read_cypher("count_nodes.cypher")).single(strict=True)["node_count"]
            # 스키마 v1.1 이전 형식(violation_code 속성, PROHIBITS 관계)으로 적재된 노드·관계를 먼저 옮긴다
            session.run(read_cypher("migrate_schema_v1_1.cypher"),
                        {"rule_version": legal_params["rows"][0]["violation"]["rule_version"]}).consume()
            session.run(read_cypher("seed_legal.cypher"), legal_params).consume()
            sample_params = {"fixture_id": fixture["fixture_id"], "nodes": fixture["nodes"]}
            session.run(read_cypher("seed_fixture_migrate.cypher"), sample_params).consume()
            session.run(read_cypher("seed_fixture_nodes.cypher"), sample_params).consume()
            session.run(read_cypher("seed_fixture_cleanup.cypher"), {"fixture_id": fixture["fixture_id"]}).consume()
            node_by_key = {row["key"]: row for row in fixture["nodes"]}
            for legal_row in legal_params["rows"]:
                violation = legal_row["violation"]
                node_by_key[violation["code"]] = {
                    "key": violation["code"], "label": "ViolationType",
                    "id_key": "code", "id": violation["code"],
                }
            rels = []
            for rel in fixture["relationships"]:
                start, end = node_by_key[rel["from"]], node_by_key[rel["to"]]
                rels.append({"from": {"label": start["label"], "id_key": start["id_key"], "id": start["id"]},
                             "to": {"label": end["label"], "id_key": end["id_key"], "id": end["id"]},
                             "type": rel["type"], "properties": rel.get("properties", {})})
            session.run(read_cypher("seed_fixture_relationships.cypher"), {"relationships": rels}).consume()
            cq_meta = list(csv.DictReader((QUERIES / "cq_questions.csv").open(encoding="utf-8-sig", newline="")))
            results = []
            multihop_rows = [dict(record) for record in session.run(read_cypher("multihop_product_risk_law.cypher"))]
            from scripts.measure_graph_quality import _plan_text, _plan_totals
            plans = []
            for item in cq_meta:
                query = read_cypher(f"{item['cq_id'].lower().replace('-', '_')}.cypher")
                rows = [dict(record) for record in session.run(query)]
                prof = session.run("PROFILE " + query)
                list(prof)
                summary = prof.consume()
                db_hits, _ = _plan_totals(summary.profile)
                server_ms = (summary.result_available_after or 0) + (summary.result_consumed_after or 0)
                plans.append(f"### {item['cq_id']} — {item['question']} (rows={len(rows)}, dbHits={db_hits}, "
                             f"server_ms={server_ms})\n```text\n" + "\n".join(_plan_text(summary.profile)) + "\n```")
                results.append({"cq_id": item["cq_id"], "question": item["question"], "row_count": len(rows),
                                "status": "PASS" if rows else "NO_DATA", "rows": rows,
                                "db_hits": db_hits, "profile_server_ms": server_ms, "cypher": query.strip()})
            after_nodes = session.run(read_cypher("count_nodes.cypher")).single(strict=True)["node_count"]
            after_rels = session.run(read_cypher("count_relationships.cypher")).single(strict=True)["relationship_count"]
    finally:
        driver.close()
    report = {
        "run_at_utc": datetime.now(timezone.utc).isoformat(), "neo4j_version": version,
        "nodes_before": before, "nodes_after": after_nodes, "relationships_after": after_rels,
        "fixture_id": fixture["fixture_id"], "fixture_warning": fixture["warning"],
        "source_document_id": legal_params["source_id"], "source_path": legal_params["law"]["source_path"],
        "source_title": legal_params["law"]["title"], "source_promulgation_no": legal_params["law"]["promulgation_no"],
        "source_effective_from": legal_params["law"]["effective_from"], "law_s_p_o_count": len(legal_params["rows"]),
        "cqs": results, "multihop_query": read_cypher("multihop_product_risk_law.cypher").strip(),
        "multihop_rows": multihop_rows,
        "limitations": [fixture["warning"],
                        "ViolationType 키는 시행령 별표1 호-목 코드 code + rule_version(스키마 v1.1, 백엔드 VIOLATION_CODES)이며, 각 코드는 DEFINED_BY로 법 제8조제1항 해당 호 원문에 연결됩니다(1~8호 세부 유형은 시행령 별표1, 9·10호는 법조항 코드 법8-1-N). 폐기 코드는 삭제하지 않고 status/deprecated_at로 구분합니다. 백엔드 코드 집합의 완전성(생략된 목, 법8-1-9 추가)은 부록 D 기준 확인이 필요합니다.",
                        "가상 광고 표현의 위험 유형 연결은 테스트 추론이며 실제 위법 판단이 아닙니다.",
                        "어린이 기호식품 플래그는 테스트 값이며 실제 제품·법령 적용 검증이 아닙니다."],
    }
    PROFILE_OUT.write_text(
        f"# 픽스처 CQ PROFILE 계획 (스키마 v1.2, Neo4j {version}, {report['run_at_utc']})\n\n"
        "로컬 `neo4j` DB의 CQ 픽스처(대부분 가상 데이터, CQ-07만 실제 법령 원문)에 PROFILE 을 1회 실행한 계획이다.\n\n"
        + "\n\n".join(plans) + "\n", encoding="utf-8")
    (OUT / "cq_execution_results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    with (OUT / "cq_execution_summary.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["cq_id", "question", "status", "row_count", "db_hits", "profile_server_ms", "data_status"])
        writer.writeheader()
        for item in results:
            statuses = sorted({encode_value(row.get("데이터구분")) for row in item["rows"] if row.get("데이터구분")})
            writer.writerow({"cq_id": item["cq_id"], "question": item["question"], "status": item["status"], "row_count": item["row_count"],
                             "db_hits": item["db_hits"], "profile_server_ms": item["profile_server_ms"], "data_status": "; ".join(statuses)})
    legal_rows = next(x["rows"] for x in results if x["cq_id"] == "CQ-07")
    with (OUT / "law_spo_triples.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(legal_rows[0]) if legal_rows else [])
        writer.writeheader(); writer.writerows(legal_rows)
    render_html(report, OUT / "cq_execution_report.html")
    render_graph(report, OUT / "ontology_cq_graph.svg")
    print(json.dumps({"neo4j_version": version, "nodes_before": before, "nodes_after": after_nodes,
                      "relationships_after": after_rels,
                      "cqs": [{"id": x["cq_id"], "status": x["status"], "rows": x["row_count"]} for x in results],
                      "output": str(OUT)}, ensure_ascii=False, indent=2))
    return report


def render_html(report: dict, target: Path) -> None:
    cards = []
    for item in report["cqs"]:
        headers = list(item["rows"][0]) if item["rows"] else []
        table = "<p>조회 결과 0행</p>" if not headers else "<table><thead><tr>" + "".join(f"<th>{html.escape(str(h))}</th>" for h in headers) + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{html.escape(encode_value(row.get(h)))}</td>" for h in headers) + "</tr>" for row in item["rows"]) + "</tbody></table>"
        cards.append(f"<section><h2>{html.escape(item['cq_id'])} · {html.escape(item['question'])}</h2><p>상태: {item['status']} · 반환 행: {item['row_count']}</p><details><summary>실행한 Cypher</summary><pre>{html.escape(item['cypher'])}</pre></details>{table}</section>")
    legal = next(x for x in report["cqs"] if x["cq_id"] == "CQ-07")
    headers = list(legal["rows"][0]) if legal["rows"] else []
    law_table = "<table><thead><tr>" + "".join(f"<th>{html.escape(str(h))}</th>" for h in headers) + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{html.escape(encode_value(row.get(h)))}</td>" for h in headers) + "</tr>" for row in legal["rows"]) + "</tbody></table>"
    limits = "".join(f"<li>{html.escape(x)}</li>" for x in report["limitations"])
    multi_headers = list(report["multihop_rows"][0]) if report["multihop_rows"] else []
    multi_table = "<p>조회 결과 0행</p>" if not multi_headers else "<table><thead><tr>" + "".join(f"<th>{html.escape(str(h))}</th>" for h in multi_headers) + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{html.escape(encode_value(row.get(h)))}</td>" for h in multi_headers) + "</tr>" for row in report["multihop_rows"]) + "</tbody></table>"
    doc = f"""<!doctype html><html lang='ko'><meta charset='utf-8'><title>온톨로지 CQ 실행 검증</title>
    <style>body{{font:15px/1.55 'Malgun Gothic',sans-serif;color:#1d2939;margin:32px auto;max-width:1200px;padding:0 20px;background:#f7f9fc}}h1{{color:#163a5f}}section{{background:white;border:1px solid #d0d5dd;border-radius:10px;padding:18px;margin:18px 0}}table{{border-collapse:collapse;width:100%;margin-top:12px;background:white}}th,td{{border:1px solid #d0d5dd;padding:8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}}th{{background:#eef4fa}}pre{{white-space:pre-wrap;background:#101828;color:#e6edf3;padding:14px;border-radius:8px;overflow:auto}}.notice{{background:#fff8e6;padding:14px;border-left:4px solid #e5a000}}img{{max-width:100%;height:auto}}</style>
    <h1>Neo4j 온톨로지 실행 결과</h1><p>Neo4j {html.escape(report['neo4j_version'])} · {html.escape(report['run_at_utc'])} · 노드 {report['nodes_after']} · 관계 {report['relationships_after']} · 법령 S-P-O {report['law_s_p_o_count']}개</p>
    <p class='notice'>{html.escape(report['fixture_warning'])}<br>법령 원문: {html.escape(report['source_title'])}, {html.escape(report['source_promulgation_no'])}, 시행일 {html.escape(report['source_effective_from'])}, 문서 ID {html.escape(report['source_document_id'])}</p>
    <h2>멀티홉 Cypher 실행 결과</h2><details><summary>실행한 Cypher</summary><pre>{html.escape(report['multihop_query'])}</pre></details>{multi_table}
    <h2>실행 그래프 개요</h2><img src='ontology_cq_graph.svg' alt='온톨로지 실행 그래프'><h2>실제 법령 S-P-O</h2>{law_table}<h2>CQ 실행 결과</h2>{''.join(cards)}<h2>해석 범위</h2><ul>{limits}</ul></html>"""
    target.write_text(doc, encoding="utf-8")


def render_graph(report: dict, target: Path) -> None:
    positions = {"광고(가상)":(110,130),"광고 표현(가상)":(340,130),"위반 유형":(600,130),"AI 판정(가상)":(860,130),"후속 업무(가상)":(1110,130),"제품(가상)":(110,340),"제품 원재료(가상)":(320,340),"원재료(가상)":(530,340),"기능성 인정(가상)":(740,340),"허용 문구(가상)":(950,340),"법령 조항(실제)":(480,570),"Evidence(원문)":(760,570),"법령 문서(실제)":(1050,570)}
    edges = [("광고(가상)","광고 표현(가상)","HAS_CLAIM"),("광고 표현(가상)","위반 유형","INDICATES_RISK_OF"),("AI 판정(가상)","광고 표현(가상)","ANALYZES"),("AI 판정(가상)","후속 업무(가상)","GENERATES_TASK"),("제품(가상)","광고(가상)","ADVERTISED_AS"),("제품(가상)","제품 원재료(가상)","CONTAINS"),("제품 원재료(가상)","원재료(가상)","REFERS_TO"),("원재료(가상)","기능성 인정(가상)","HAS_CLAIM"),("기능성 인정(가상)","허용 문구(가상)","ALLOWS"),("위반 유형","법령 조항(실제)","DEFINED_BY"),("Evidence(원문)","법령 조항(실제)","EVIDENCE_FROM"),("법령 조항(실제)","법령 문서(실제)","PART_OF")]
    elements=["<svg xmlns='http://www.w3.org/2000/svg' width='1240' height='720' viewBox='0 0 1240 720'><defs><marker id='arrow' markerWidth='10' markerHeight='8' refX='8' refY='4' orient='auto'><path d='M0,0 L10,4 L0,8 z' fill='#667085'/></marker></defs><rect width='100%' height='100%' fill='white'/>","<text x='620' y='42' text-anchor='middle' font-size='24' font-family='sans-serif' font-weight='bold' fill='#163a5f'>Neo4j 실행 그래프 · CQ 경로 및 법령 S-P-O</text>"]
    for a,b,label in edges:
        x1,y1=positions[a]; x2,y2=positions[b]; dx=x2-x1; dy=y2-y1; length=max((dx*dx+dy*dy)**.5,1); sx=x1+dx/length*82; sy=y1+dy/length*30; ex=x2-dx/length*84; ey=y2-dy/length*30
        elements.append(f"<line x1='{sx}' y1='{sy}' x2='{ex}' y2='{ey}' stroke='#667085' stroke-width='2' marker-end='url(#arrow)'/><text x='{(sx+ex)/2}' y='{(sy+ey)/2-8}' text-anchor='middle' font-size='11' font-family='sans-serif' fill='#344054'>{html.escape(label)}</text>")
    for label,(x,y) in positions.items():
        color='#e8f5ed' if '실제' in label else '#fff4db'; elements.append(f"<rect x='{x-82}' y='{y-30}' width='164' height='60' rx='12' fill='{color}' stroke='#475467' stroke-width='2'/><text x='{x}' y='{y+6}' text-anchor='middle' font-size='13' font-family='sans-serif' font-weight='bold' fill='#1d2939'>{html.escape(label)}</text>")
    elements.append(f"<text x='32' y='670' font-size='13' font-family='sans-serif' fill='#475467'>Neo4j {html.escape(report['neo4j_version'])} · {report['nodes_after']} nodes · {report['relationships_after']} relationships · CQ 10개 실행</text><text x='1208' y='670' text-anchor='end' font-size='13' font-family='sans-serif' fill='#475467'>초록: 법령 원문 · 노랑: 가상 테스트</text></svg>")
    target.write_text("\n".join(elements), encoding="utf-8")


if __name__ == "__main__":
    execute()
