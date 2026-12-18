"""시행령 별표1 위반 유형(ViolationType) 시드를 Neo4j(Aura)에 적재한다.

코드 집합은 data/ontology_validation/law_violation_mapping.json(백엔드 합의: 시행령 별표1 기준, 9호는 법8-1-9,
목 예시 없는 법 호는 법8-1-N, 폐기 코드는 status/deprecated_at 로 표시)을 그대로 쓴다.

각 코드는 근거 조항 두 단계에 DEFINED_BY 로 연결한다(스키마 v1.1: LegalProvision = 원문 청크 하나).
  basis_level='법 조항'          → 식품 등의 표시·광고에 관한 법률 제8조제1항 제N호 (조항 색인으로 provision_id)
  basis_level='시행령 별표1 세부' → 시행령 별표1의 해당 호·목 행 청크 (1~8호 코드만. 9·10호는 별표1에 없다)
키: ViolationType = code + rule_version, LegalProvision = provision_id, LegalDocument = source_id,
Evidence = evidence_id — 평가 샘플 로더·CQ 시드와 같아 기존 노드와 합쳐진다. MERGE 라 다시 실행해도 같다.
출처 추적(결함 D4): 근거 조항의 원문 청크를 전수 적재 로더와 같은 키로 Chunk(chunk_id)·Document(document_id)에 넣고
Document-[:HAS_CHUNK]->Chunk, Evidence-[:CITES]->Chunk 를 만든다. LegalProvision 키가 청크 ID 그대로라
provision_id = source_chunk_id 이다. DEFINED_BY·Evidence·LegalProvision 에도 source_chunk_id 를 남긴다.

  python scripts/load_violation_type_seed_to_neo4j.py --dry-run     # 행만 만들어 출력
  python scripts/load_violation_type_seed_to_neo4j.py --explain     # Aura 에 EXPLAIN 만(쓰기 없음)
  python scripts/load_violation_type_seed_to_neo4j.py               # 적재 + 조회 검증
  python scripts/load_violation_type_seed_to_neo4j.py --target local --database kgeval   # 로컬 측정 DB
접속: 기본(--target aura)은 평가 샘플 로더와 같은 .env 의 NEO4J_URI / NEO4J_USERNAME / NEO4J_PASSWORD / NEO4J_DATABASE,
--target local 은 NEO4J_LOCAL_URI / NEO4J_LOCAL_USER / NEO4J_LOCAL_PASSWORD(--database 로 DB 지정).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.data_chunking import chunk_store as CS  # noqa: E402
from src.data_chunking import law_pdf_parser as LP  # noqa: E402
from src.data_extraction import normalization as N  # noqa: E402
from src.data_extraction import source_meta as SM  # noqa: E402
from src.data_extraction import provision_index as PI  # noqa: E402

MAPPING_PATH = ROOT / "data" / "ontology_validation" / "law_violation_mapping.json"
BACKEND_CODES_PATH = ROOT / "src" / "backend" / "app" / "reviews" / "codes.py"
LAW_DOC = "91ecaf0c8f7a4dda"      # 식품 등의 표시·광고에 관한 법률 (법률 제21707호, 2026-11-27 시행. 옛 판 7d237411 은 그래프에 남겨 과거 날짜용)
DECREE_DOC = "426e03491e10c123"   # 같은 법 시행령
DECREE_ANNEX = f"{DECREE_DOC}:B001"

LOAD = """
UNWIND $docs AS d
  MERGE (ld:LegalDocument {source_id: d.source_id})
  SET ld += d
WITH count(*) AS _
UNWIND $rows AS row
  MERGE (v:ViolationType {code: row.violation.code, rule_version: row.violation.rule_version})
  SET v += row.violation
  WITH v, row
  UNWIND row.bases AS b
    MERGE (p:LegalProvision {provision_id: b.provision.provision_id})
    SET p += b.provision
    WITH v, b, p
    MATCH (ld:LegalDocument {source_id: b.document_id})
    MERGE (p)-[po:PART_OF]->(ld)
    SET po.source_chunk_id = b.chunk.chunk_id
    MERGE (e:Evidence {evidence_id: b.evidence.evidence_id})
    SET e += b.evidence
    MERGE (e)-[:EVIDENCE_FROM]->(p)
    // 원문 청크까지 추적(D4): 전수 적재 로더와 같은 Document·Chunk 키라 이미 있으면 합쳐진다
    MERGE (doc:Document {document_id: b.document_id})
    SET doc.title = coalesce(doc.title, b.document.title), doc.source_path = coalesce(doc.source_path, b.document.source_path),
        doc.load_source = coalesce(doc.load_source, 'violation_type_seed')
    MERGE (c:Chunk {chunk_id: b.chunk.chunk_id})
    SET c += b.chunk
    MERGE (doc)-[:HAS_CHUNK]->(c)
    MERGE (e)-[ci:CITES]->(c)
    SET ci.source_chunk_id = b.chunk.chunk_id, ci.load_source = 'violation_type_seed'
    // 같은 (유형, 조항) 쌍에는 관계 하나: 평가 샘플 로더가 먼저 만든 DEFINED_BY 와도 합쳐진다
    MERGE (v)-[r:DEFINED_BY]->(p)
    SET r.basis_level = b.basis_level, r.evidence_id = b.evidence.evidence_id, r.effective_from = b.effective_from,
        r.assertion_type = '법령 규칙', r.status = 'CONFIRMED', r.source_chunk_id = b.chunk.chunk_id
RETURN count(*) AS links
"""

VERIFY = """
MATCH (v:ViolationType {rule_version: $rule_version})
OPTIONAL MATCH (v)-[r:DEFINED_BY]->(p:LegalProvision)-[:PART_OF]->(ld:LegalDocument)
WITH v, collect({level: r.basis_level, provision: p.provision_id, law: ld.title, label: p.label}) AS bases
RETURN v.code AS code, v.name AS name, v.in_backend_codes AS in_backend, bases
ORDER BY v.law_item, coalesce(v.mok, '')
"""


def backend_codes() -> set[str]:
    text = BACKEND_CODES_PATH.read_text(encoding="utf-8")
    block = text.split("VIOLATION_CODES", 1)[1].split(")", 1)[0]
    return set(re.findall(r'"([^"]+)"', block))


def _law_meta(document_id: str) -> dict:
    reg = PI._registry()[document_id]
    data = json.loads((ROOT / reg["source_path"]).read_text(encoding="utf-8"))
    kind = "법률" if document_id == LAW_DOC else "대통령령"
    if "법령" not in data:   # law_pdf_parser 형식(국가법령정보센터 본문 화면에서 받은 판)
        doc = data["document"]
        return {"source_id": document_id, "title": doc["title"].replace("ㆍ", "·"), "document_type": kind,
                "promulgation_no": doc["notice_number"], "promulgated_at": doc["promulgated_date"],
                "effective_from": doc["effective_date"], "source_path": reg["source_path"],
                "source_url": doc.get("source_url"), "data_status": "실제 법령 원문"}
    info = data["법령"]["기본정보"]
    ymd = lambda s: f"{s[:4]}-{s[4:6]}-{s[6:]}" if s and len(s) == 8 else s  # noqa: E731
    return {"source_id": document_id, "title": info["법령명_한글"].replace("ㆍ", "·"),
            "document_type": kind, "promulgation_no": f"{kind} 제{int(info['공포번호'])}호",
            "promulgated_at": ymd(info["공포일자"]), "effective_from": ymd(info["시행일자"]),
            "source_path": reg["source_path"], "data_status": "실제 법령 원문"}


def _chunk_node(chunk: dict, law_meta: dict | None = None) -> dict:
    """근거 조항 원문 청크의 Chunk 노드 속성. 키·출처 메타는 전수 적재 로더(extraction_loader)와 같다."""
    meta = SM.for_document(chunk["document_id"])
    if not meta and law_meta:
        # 새 법률 판의 청크/출처 메타는 로컬 생성물이라 CI 체크아웃에 없을 수 있다.
        meta = {"law_name": law_meta["title"], "notice_no": law_meta["promulgation_no"],
                "effective_from": law_meta["effective_from"], "effective_from_basis": "parsed_json"}
    return {"chunk_id": chunk["chunk_id"], "document_id": chunk["document_id"], "chunk_type": chunk.get("chunk_type"),
            "source_span": chunk.get("source_span"), "source_page": chunk.get("source_page"),
            **{k: meta.get(k) for k in ("law_name", "notice_no", "effective_from", "effective_from_basis")}}


def _document_node(document_id: str) -> dict:
    reg = PI._registry()[document_id]
    return {"title": reg.get("title"), "source_path": reg.get("source_path")}


def build() -> tuple[list[dict], list[dict], str]:
    mapping = json.loads(MAPPING_PATH.read_text(encoding="utf-8"))
    amended = mapping["decree"]["amended"]
    rule_version = f"시행령 별표1({amended})"
    law_meta, decree_meta = _law_meta(LAW_DOC), _law_meta(DECREE_DOC)
    law_chunks = {r["chunk_id"]: r for r in CS.iter_chunks(document_id=LAW_DOC)}
    if not law_chunks:
        # text_chunks.jsonl은 Git 제외 파일이다. 커밋된 원문에서 동일한 ID의 청크를 재구성한다.
        source = ROOT / law_meta["source_path"]
        law_chunks = {r["chunk_id"]: r for r in LP.chunks(
            json.loads(source.read_text(encoding="utf-8")), LAW_DOC, law_meta["source_path"])}
    annex_rows = {(r.get("annex_item"), r.get("annex_subitem")): r
                  for r in CS.iter_chunks(document_id=DECREE_DOC) if r.get("parent_id") == DECREE_ANNEX}
    in_backend = backend_codes()
    law_name = N.canonical_law_name(mapping["law"]["title"])
    rows = []
    for e in mapping["violation_codes"]:
        code, item = e["violation_code"], e["law_item"]
        key = N.citation_key({"law_name": law_name, "law_name_trusted": True, "article": mapping["article"],
                              "paragraph": mapping["paragraph"], "item": item})
        hit = PI.resolve(key)
        if not hit:
            raise SystemExit(f"{code}: 법 조항을 조항 색인에서 찾지 못함 ({key})")
        lp = law_chunks[hit["provision_id"]]
        bases = [{
            "basis_level": "법 조항", "document_id": LAW_DOC, "effective_from": law_meta["effective_from"],
            "chunk": _chunk_node(lp, law_meta), "document": _document_node(LAW_DOC),
            "provision": {"provision_id": hit["provision_id"], "citation_key": key, "law_name": law_name,
                          "article": mapping["article"], "paragraph": mapping["paragraph"], "item": item,
                          "label": f"법 제{mapping['article']}조제{mapping['paragraph']}항제{item}호",
                          "text": lp["text"], "effective_from": law_meta["effective_from"],
                          "source_chunk_id": lp["chunk_id"], "data_status": "실제 법령 원문"},
            "evidence": {"evidence_id": f"EV-{code}-{LAW_DOC[:8]}", "source_id": LAW_DOC,  # 판마다 다른 근거(옛 판 EV-{code}는 그대로 둔다)
                          "source_path": law_meta["source_path"],
                         "source_chunk_id": lp["chunk_id"],
                         "locator": f"제{mapping['article']}조제{mapping['paragraph']}항제{item}호",
                         "quote": lp["text"], "review_status": "원문 대조", "assertion_type": "법령 규칙"},
        }]
        if item <= 8:   # 별표1 은 법 1~8호의 세부 유형만 담는다
            row = annex_rows.get((str(item), e.get("mok")))
            if not row:
                raise SystemExit(f"{code}: 시행령 별표1 행을 찾지 못함 ({item}, {e.get('mok')})")
            label = f"시행령 별표1 제{item}호" + (f"{e['mok']}목" if e.get("mok") else "")
            bases.append({
                "basis_level": "시행령 별표1 세부", "document_id": DECREE_DOC,
                "effective_from": decree_meta["effective_from"],
                "chunk": _chunk_node(row), "document": _document_node(DECREE_DOC),
                "provision": {"provision_id": row["chunk_id"], "law_name": decree_meta["title"],
                              "annex_no": 1, "annex_item": str(item), "annex_subitem": e.get("mok"),
                              "label": label, "text": row["text"].strip(),
                              "effective_from": decree_meta["effective_from"], "amended_at": amended,
                              "source_chunk_id": row["chunk_id"], "data_status": "실제 법령 원문"},
                "evidence": {"evidence_id": f"EV-{code}-BYEOLPYO1", "source_id": DECREE_DOC,
                             "source_path": decree_meta["source_path"], "locator": label,
                             "source_chunk_id": row["chunk_id"],
                             "quote": row["text"].strip()[:500], "review_status": "원문 대조",
                             "assertion_type": "법령 규칙"},
            })
        rows.append({
            "violation": {"code": code, "rule_version": rule_version, "name": e["name"],
                          "code_system": mapping["code_system"], "law_item": item, "mok": e.get("mok"),
                          "basis": e.get("basis"), "status": e.get("status", "active"),
                          "deprecated_at": e.get("deprecated_at"), "detail_status": e.get("detail_status"),
                          "source_title": mapping["decree"]["title"], "byeolpyo_amended_at": amended,
                          "decree_effective_from": decree_meta["effective_from"],
                          "in_backend_codes": code in in_backend, "data_status": "시행령 별표1 코드표(백엔드 합의)"},
            "bases": bases,
        })
    return rows, [law_meta, decree_meta], rule_version


def driver(target: str = "aura"):
    from dotenv import load_dotenv
    from neo4j import GraphDatabase, TrustAll
    load_dotenv(ROOT / ".env", override=False)
    if target == "local":
        return GraphDatabase.driver(os.environ["NEO4J_LOCAL_URI"],
                                    auth=(os.getenv("NEO4J_LOCAL_USER", "neo4j"), os.environ["NEO4J_LOCAL_PASSWORD"]))
    uri, password = os.getenv("NEO4J_URI"), os.getenv("NEO4J_PASSWORD")
    if not uri or not password:
        raise RuntimeError("NEO4J_URI and NEO4J_PASSWORD are required")
    options = {}
    if os.getenv("NEO4J_TRUST_ALL", "").lower() in {"1", "true", "yes"}:
        uri = "neo4j://" + uri.split("://", 1)[1] if uri.startswith("neo4j+") else uri
        options = {"encrypted": True, "trusted_certificates": TrustAll()}
    return GraphDatabase.driver(uri, auth=(os.getenv("NEO4J_USERNAME", "neo4j"), password), **options)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="행만 만들어 요약 출력(접속 안 함)")
    ap.add_argument("--explain", action="store_true", help="Aura 에 EXPLAIN 만 실행(쓰기 없음)")
    ap.add_argument("--target", choices=("aura", "local"), default="aura", help="aura=NEO4J_*, local=NEO4J_LOCAL_*")
    ap.add_argument("--database", default=None, help="데이터베이스 이름(기본: aura 는 NEO4J_DATABASE, local 은 neo4j)")
    args = ap.parse_args()
    rows, docs, rule_version = build()
    summary = {"rule_version": rule_version, "codes": len(rows),
               "links": sum(len(r["bases"]) for r in rows),
               "not_in_backend_codes": [r["violation"]["code"] for r in rows if not r["violation"]["in_backend_codes"]]}
    if args.dry_run:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        for r in rows:
            print(r["violation"]["code"].ljust(9), " | ".join(f"{b['basis_level']}: {b['provision']['provision_id']}"
                                                         for b in r["bases"]))
        return
    drv = driver(args.target)   # .env 를 읽으므로 데이터베이스 이름보다 먼저
    db = args.database or (os.getenv("NEO4J_DATABASE", "neo4j") if args.target == "aura" else "neo4j")
    try:
        with drv.session(database=db) as s:
            if args.explain:
                s.run("EXPLAIN " + LOAD, docs=docs, rows=rows).consume()
                s.run("EXPLAIN " + VERIFY, rule_version=rule_version).consume()
                print("EXPLAIN OK", json.dumps(summary, ensure_ascii=False))
                return
            for _ in range(2):   # 두 번째는 재적재(멱등 확인)
                links = s.run(LOAD, docs=docs, rows=rows).single()["links"]
            result = [dict(r) for r in s.run(VERIFY, rule_version=rule_version)]
        print(json.dumps({**summary, "links_written": links, "verify": result}, ensure_ascii=False, indent=2))
    finally:
        drv.close()


if __name__ == "__main__":
    main()
