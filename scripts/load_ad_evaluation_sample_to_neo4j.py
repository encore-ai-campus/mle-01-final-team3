"""Build the evaluation sample from extraction_result and load/verify Neo4j.

- 입력: 파이프라인이 낸 extraction_result (손 추출 금지)
- 다중 AdvertisementClaim 지원(한 청크에 표현이 여러 개여도 모두 보존)
- 적재 전 uniqueness 제약 생성, MERGE로 멱등 적재, UNVERIFIED 기본
- Advertisement 키 = advertisement_id (Neo4j 스키마 설계서 v1.1 §2·§7).
  백엔드 광고는 review_id(revw_NNN), 평가 샘플은 AD-EVAL-…, CQ 픽스처는 AD-TEST-… 로 접두어가 달라 충돌하지 않는다.
  평가 샘플은 백엔드 원장에 없으므로 review_id 는 비우고 ad_source='evaluation_sample' 로 구분한다.
- 위반 코드·조항까지 이어지는 샘플(--preset enforcement)은 추출 결과에 ViolationType·LegalProvision·DEFINED_BY 와
  claim→ViolationType INDICATES_RISK_OF(source_confirmed)가 있을 때만 그 경로를 적재한다(추정 연결 금지).
  ViolationType 키 = code + rule_version, LegalProvision 키 = provision_id(document_id:chunk_id) — 스키마 v1.1·CQ 시드와 같다.

샘플 프리셋:
  ocr_caption (기본) : 사례집 OCR 캡션. 광고 표현만 후보로 추출, 위반 코드·조항 미확인
  enforcement        : 식품안전나라 처분 R005006. 표현 → 위반 코드 3 → 식품표시광고법 제8조제1항제3호
  python scripts/load_ad_evaluation_sample_to_neo4j.py --preset enforcement --extract --no-load
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from dotenv import load_dotenv
from neo4j import GraphDatabase, TrustAll

ROOT = Path(__file__).resolve().parents[1]
import sys  # noqa: E402
sys.path.insert(0, str(ROOT))
from src.data_chunking import chunk_store as CS  # noqa: E402
UNKNOWN = "미확인"
DEFAULT_CHUNK = ROOT / "data" / "data_chunking" / "structured_chunks.jsonl"
PRESETS = {
    "ocr_caption": {
        "chunk_id": "fc1959b68d6d1e90:PG012:S0039",
        "sample": ROOT / "data" / "data_evaluation" / "발표용_실제광고_평가샘플.json",
        "extraction": ROOT / "data" / "data_extraction" / "extraction_result_ad_eval_fc1959b68d6d1e90_pg012_s0039.json",
    },
    "enforcement": {
        "chunk_id": "e25157ee2a78cbf1:R005006",
        "sample": ROOT / "data" / "data_evaluation" / "발표용_처분사례_평가샘플.json",
        "extraction": ROOT / "data" / "data_extraction" / "extraction_result_ad_eval_e25157ee2a78cbf1_r005006.jsonl",
    },
}
DEFAULT_TARGET = PRESETS["ocr_caption"]["chunk_id"]

# 이전 버전은 Advertisement 를 sample_id 로 MERGE 했다. 기존 노드에 advertisement_id 를 옮겨 적은 뒤
# 옛 제약을 지우고 스키마 키(advertisement_id) 제약을 건다. 순서: MIGRATE → DROP → CONSTRAINTS.
MIGRATE_LEGACY_AD = """
MATCH (a:Advertisement {sample_id:$sid})
WHERE a.advertisement_id IS NULL OR a.advertisement_id <> $adid
SET a.advertisement_id = $adid
"""
DROP_LEGACY = ["DROP CONSTRAINT ad_sample_unique IF EXISTS"]

CONSTRAINTS = [
    "CREATE CONSTRAINT advertisement_id_unique IF NOT EXISTS FOR (n:Advertisement) REQUIRE n.advertisement_id IS UNIQUE",
    "CREATE CONSTRAINT ad_claim_unique IF NOT EXISTS FOR (n:AdvertisementClaim) REQUIRE n.claim_id IS UNIQUE",
    "CREATE CONSTRAINT evidence_unique IF NOT EXISTS FOR (n:Evidence) REQUIRE n.evidence_id IS UNIQUE",
    "CREATE CONSTRAINT document_unique IF NOT EXISTS FOR (n:Document) REQUIRE n.document_id IS UNIQUE",
    "CREATE CONSTRAINT chunk_unique IF NOT EXISTS FOR (n:Chunk) REQUIRE n.chunk_id IS UNIQUE",
]

# 재적재 잔재 방지: 적재 전 해당 sample 광고의 기존 claim/Evidence를 제거한다.
# (claim_id 체계가 바뀌어도 옛 claim이 쌓이지 않게 함. Advertisement·Document·Chunk는 유지)
CLEANUP = """
MATCH (a:Advertisement {advertisement_id:$adid})-[:HAS_CLAIM]->(ac:AdvertisementClaim)
OPTIONAL MATCH (ac)-[:ASSERTS]->(e:Evidence)
DETACH DELETE ac, e
"""

# 광고(Advertisement) 노드 1개 + 청크 1개를 먼저 MERGE, 그 다음 claim 목록을 UNWIND해 각각 적재
LOAD = """
MERGE (a:Advertisement {advertisement_id:$adid})
SET a.sample_id=$sid, a.review_id=$review_id, a.ad_source=$ad_source, a.text=$text, a.source_chunk_id=$scid
MERGE (d:Document {document_id:$did}) SET d.source_path=$path
MERGE (c:Chunk {chunk_id:$scid}) SET c.document_id=$did, c.source_chunk_id=$scid, c.chunk_type=$ctype, c.text=$text, c.source_page=$page, c.source_span=$span
MERGE (d)-[:HAS_CHUNK]->(c)
WITH a, c
UNWIND $claims AS cl
  MERGE (ac:AdvertisementClaim {claim_id: cl.claim_id}) SET ac.text=cl.expression
  MERGE (a)-[:HAS_CLAIM]->(ac)
  MERGE (e:Evidence {evidence_id: cl.evidence_id}) SET e.source_chunk_id=$scid, e.quote=cl.quote, e.verification_status=cl.verification_status
  MERGE (ac)-[:ASSERTS]->(e)
  MERGE (e)-[:CITES]->(c)
"""

# 위반 코드·조항 경로. 추출 결과에 근거가 있을 때만 실행한다(make_sample 의 legal 블록).
LOAD_LEGAL = """
MERGE (v:ViolationType {code:$code, rule_version:$rule_version})
SET v.name=$vname, v.code_system=$code_system
MERGE (p:LegalProvision {provision_id:$pid})
SET p.citation_key=$citation_key, p.law_name=$law_name, p.article=$article, p.paragraph=$paragraph, p.item=$item
MERGE (ld:LegalDocument {source_id:$law_doc})
MERGE (p)-[:PART_OF]->(ld)
MERGE (v)-[dr:DEFINED_BY]->(p)
SET dr.assertion_type='법령 규칙', dr.status='CONFIRMED'
WITH v
UNWIND $risk_claims AS rc
  MATCH (ac:AdvertisementClaim {claim_id: rc.claim_id})
  MERGE (ac)-[r:INDICATES_RISK_OF]->(v)
  SET r.status='CONFIRMED', r.evidence_id=rc.evidence_id, r.source_chunk_id=$scid, r.basis=rc.basis
"""

VERIFY = """
MATCH (a:Advertisement {advertisement_id:$adid})-[:HAS_CLAIM]->(ac:AdvertisementClaim)-[:ASSERTS]->(e:Evidence)-[:CITES]->(c:Chunk)<-[:HAS_CHUNK]-(d:Document)
OPTIONAL MATCH (ac)-[r:INDICATES_RISK_OF {status:'CONFIRMED'}]->(:ViolationType)-[:DEFINED_BY]->(:LegalProvision)
RETURN count(DISTINCT a) AS advertisements, count(DISTINCT ac) AS claims, count(DISTINCT e) AS evidence,
       count(DISTINCT c) AS chunks, count(DISTINCT d) AS documents, count(DISTINCT r) AS confirmed_risk_basis
"""

# 고아 노드(연결 안 된 핵심 노드) 점검
ORPHANS = """
MATCH (n) WHERE (n:AdvertisementClaim OR n:Evidence OR n:Chunk) AND NOT (n)--()
RETURN labels(n) AS labels, count(n) AS orphans
"""


def records(path: Path):
    with path.open(encoding="utf-8") as fh:
        if path.suffix.lower() == ".jsonl":
            yield from (json.loads(line) for line in fh if line.strip())
        else:
            value = json.load(fh)
            yield from (value if isinstance(value, list) else [value])


def extraction_for(path: Path, chunk_id: str) -> dict:
    for record in records(path):
        source = record.get("source", {})
        if source.get("chunk_id") == chunk_id or source.get("source_chunk_id") == chunk_id:
            return record
    raise LookupError(f"No extraction_result for {chunk_id}: {path}")


def entity(entities, kind):
    return next((item for item in entities if item.get("entity_type") == kind), {})


def _claim_quote(claim: dict) -> str:
    ev = claim.get("evidence") or []
    if ev and ev[0].get("quote"):
        return ev[0]["quote"]
    return claim.get("mention", "")


def _legal_chain(result: dict, claim_entities: list[dict], claims: list[dict]) -> dict | None:
    """추출 결과에서 claim → ViolationType → LegalProvision 경로를 찾는다. 근거가 모두 있을 때만 반환."""
    entities = {e["entity_id"]: e for e in result.get("entities", [])}
    rels = result.get("relationships", [])
    defined = [r for r in rels if r["predicate"] == "DEFINED_BY" and r["relationship_status"] == "source_confirmed"]
    if not defined:
        return None
    vt, prov = entities.get(defined[0]["subject_id"]), entities.get(defined[0]["object_id"])
    if not vt or not prov or vt["entity_type"] != "ViolationType" or prov["entity_type"] != "LegalProvision":
        return None
    risky = {r["subject_id"] for r in rels if r["predicate"] == "INDICATES_RISK_OF"
             and r["object_id"] == vt["entity_id"] and r["relationship_status"] == "source_confirmed"}
    risk_claims = [{"claim_id": c["claim_id"], "evidence_id": c["evidence_id"],
                    "basis": "처분 위반 내용(VILTCN)에 표현과 위반 조항이 함께 명시"}
                   for ent, c in zip(claim_entities, claims)
                   if ent["entity_id"] in risky and c["verification_status"] == "CONFIRMED"]
    pa = prov.get("attributes", {})
    return {
        "violation_code": vt["official_id"], "violation_name": vt["mention"],
        "rule_version": vt["attributes"].get("rule_version"), "code_system": vt["attributes"].get("code_system"),
        "provision_id": prov["official_id"], "citation_key": pa.get("citation_key"), "law_name": pa.get("law_name"),
        "article": pa.get("article"), "paragraph": pa.get("paragraph"), "item": pa.get("item"),
        "law_document_id": pa.get("document_id"), "risk_claims": risk_claims,
    }


def make_sample(chunk: dict, result: dict) -> dict:
    chunk_id = chunk["chunk_id"]
    source = result.get("source", {})
    if source.get("chunk_id") != chunk_id:
        raise ValueError("extraction_result source.chunk_id does not match chunk_id")
    entities = result.get("entities", [])
    text = chunk.get("text", "")
    sid = chunk.get("source_chunk_id", chunk_id)

    # 다중 AdvertisementClaim 보존
    claim_entities = [e for e in entities if e.get("entity_type") == "AdvertisementClaim"]
    claims = []
    for i, claim in enumerate(claim_entities, start=1):
        quote = _claim_quote(claim)
        quote_matches = bool(quote) and quote in text
        verification = "CONFIRMED" if quote_matches and claim.get("extraction_status") == "source_confirmed" else "UNVERIFIED"
        claims.append({
            "claim_id": f"AD-EVAL-{sid.replace(':', '-')}:CLAIM:{i:02d}",
            "expression": claim.get("mention") or UNKNOWN,
            "quote": quote or text,
            "quote_matches_source": quote_matches,
            "extraction_status": claim.get("extraction_status", UNKNOWN),
            "verification_status": verification,
            "evidence_id": f"EV-AD-EVAL-{sid.replace(':', '-')}:{i:02d}",
        })

    def value(kind):
        item = entity(entities, kind)
        return item.get("official_id") or item.get("normalized_value") or UNKNOWN

    def mention(kind):
        return entity(entities, kind).get("mention") or UNKNOWN

    sample_id = f"AD-EVAL-{sid.replace(':', '-')}"
    legal = _legal_chain(result, claim_entities, claims)
    for c in claims:
        c["risk_confirmed"] = bool(legal) and any(rc["claim_id"] == c["claim_id"] for rc in legal["risk_claims"])
    if legal:
        reason = (f"처분 원문에 광고 표현과 {legal['law_name']} 제{legal['article']}조제{legal['paragraph']}항제{legal['item']}호가 "
                  f"함께 명시되고, 그 호의 별표1 코드가 {legal['violation_code']} 하나뿐이라 코드·조항까지 연결")
    else:
        reason = "OCR 캡션 경로는 광고 표현만 후보로 추출하며, 광고 ID·위반 코드·근거 조항은 생성하지 않아 미확인으로 보존"
    return {
        "sample_id": sample_id,
        "selection_basis": "final structured_chunks + extraction_result",
        # 스키마 키. 백엔드 원장에 없는 평가 샘플이므로 sample_id 를 그대로 광고 ID 로 쓴다(review_id 없음).
        "advertisement_id": sample_id,
        "review_id": None,
        "ad_source": "evaluation_sample",
        "advertisement_text": text,
        "source": {"document_id": chunk["document_id"], "source_chunk_id": sid, "chunk_type": chunk["chunk_type"],
                   "source_page": chunk.get("source_page"), "source_span": chunk.get("source_span"), "source_path": chunk.get("source_path")},
        "evaluation": {
            "violation_type_code": legal["violation_code"] if legal else value("ViolationType"),
            "violation_type_name": legal["violation_name"] if legal else mention("ViolationType"),
            "legal_provision": legal["provision_id"] if legal else value("LegalProvision"),
            "claims": [{"expression": c["expression"], "quote": c["quote"],
                        "quote_matches_source": c["quote_matches_source"], "verification_status": c["verification_status"]}
                       for c in claims],
            "overall_verification": "UNVERIFIED" if any(c["verification_status"] != "CONFIRMED" for c in claims) or not claims else "CONFIRMED",
            "reason": reason,
        },
        "legal": legal,
        "claims": claims,
        "evidence": [{"evidence_id": c["evidence_id"], "predicate": "AdvertisementClaim source trace",
                      "source_chunk_id": sid, "quote": c["quote"], "verification_status": c["verification_status"]} for c in claims],
        "neo4j_load_policy": {"create_confirmed_risk_edge": bool(legal and legal["risk_claims"]),
                              "create_confirmed_legal_edge": bool(legal)},
        "extraction": {"result_record": result},
    }


def extract(chunk_path: Path | None, extraction_path: Path, output_path: Path, target: str = DEFAULT_TARGET) -> dict:
    """chunk_path 가 None 이면 청크 저장소(분리 파일 우선)에서 찾는다."""
    chunk = CS.find_chunk(target, source=chunk_path)
    if chunk is None:
        raise LookupError(f"Final chunk not found: {target}")
    sample = make_sample(chunk, extraction_for(extraction_path, target))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return sample


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--extract", action="store_true")
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--no-load", action="store_true", help="샘플만 생성/검증, Neo4j 적재 안 함")
    parser.add_argument("--preset", choices=sorted(PRESETS), default="ocr_caption",
                        help="샘플 묶음(청크 ID·샘플·추출 결과 경로). 아래 개별 옵션이 있으면 그 값이 우선")
    parser.add_argument("--sample", type=Path, default=None)
    parser.add_argument("--chunk", type=Path, default=None, help=f"이 파일에서 찾음(기본: 청크 저장소, 원본={DEFAULT_CHUNK.name})")
    parser.add_argument("--extraction", type=Path, default=None)
    parser.add_argument("--chunk-id", default=None, help="--extract 로 샘플을 만들 대상 청크 ID")
    args = parser.parse_args()
    preset = PRESETS[args.preset]
    args.sample = args.sample or preset["sample"]
    args.extraction = args.extraction or preset["extraction"]
    args.chunk_id = args.chunk_id or preset["chunk_id"]

    def from_root(path: Path) -> Path:
        return path.resolve() if path.is_absolute() else (ROOT / path).resolve()

    sample_path, extraction_path = from_root(args.sample), from_root(args.extraction)
    chunk_path = from_root(args.chunk) if args.chunk else None

    if args.extract:
        extract(chunk_path, extraction_path, sample_path, args.chunk_id)
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    # 이전 형식 샘플(advertisement_id='미확인')도 스키마 키로 읽는다
    if sample.get("advertisement_id") in (None, "", UNKNOWN):
        sample["advertisement_id"] = sample["sample_id"]
    sample.setdefault("review_id", None)
    sample.setdefault("ad_source", "evaluation_sample")
    if args.no_load:
        legal = sample.get("legal")
        print(json.dumps({"sample": sample_path.name, "claims": [c["expression"] for c in sample.get("claims", [])],
                          "violation_code": legal and legal["violation_code"], "provision_id": legal and legal["provision_id"],
                          "risk_claims": legal and len(legal["risk_claims"])}, ensure_ascii=False, indent=2))
        return

    load_dotenv(ROOT / ".env", override=False)
    uri, user, password, database = os.getenv("NEO4J_URI"), os.getenv("NEO4J_USERNAME", "neo4j"), os.getenv("NEO4J_PASSWORD"), os.getenv("NEO4J_DATABASE", "neo4j")
    if not uri or not password:
        raise RuntimeError("NEO4J_URI and NEO4J_PASSWORD are required")
    options = {}
    if os.getenv("NEO4J_TRUST_ALL", "").lower() in {"1", "true", "yes"}:
        uri = "neo4j://" + uri.split("://", 1)[1] if uri.startswith("neo4j+") else uri
        options = {"encrypted": True, "trusted_certificates": TrustAll()}
    driver = GraphDatabase.driver(uri, auth=(user, password), **options)
    src = sample["source"]
    params = {
        "sid": sample["sample_id"], "adid": sample["advertisement_id"], "text": sample["advertisement_text"],
        "review_id": sample["review_id"], "ad_source": sample["ad_source"],
        "did": src["document_id"], "path": src["source_path"], "scid": src["source_chunk_id"],
        "ctype": src.get("chunk_type"), "page": src.get("source_page"), "span": src.get("source_span"),
        "claims": sample["claims"],
    }
    try:
        with driver.session(database=database) as session:
            if not args.verify_only:
                session.run(MIGRATE_LEGACY_AD, sid=params["sid"], adid=params["adid"]).consume()
                for q in DROP_LEGACY + CONSTRAINTS:
                    session.run(q).consume()
                session.run(CLEANUP, adid=params["adid"]).consume()  # 기존 claim/Evidence 제거(잔재 방지)
                for _ in range(2):  # 두 번째는 재적재(멱등 확인)
                    session.run(LOAD, **params).consume()
                    if (legal := sample.get("legal")):
                        session.run(LOAD_LEGAL, scid=params["scid"], code=legal["violation_code"],
                                    rule_version=legal["rule_version"], vname=legal["violation_name"],
                                    code_system=legal["code_system"], pid=legal["provision_id"],
                                    citation_key=legal["citation_key"], law_name=legal["law_name"],
                                    article=legal["article"], paragraph=legal["paragraph"], item=legal["item"],
                                    law_doc=legal["law_document_id"], risk_claims=legal["risk_claims"]).consume()
            summary = dict(session.run(VERIFY, adid=params["adid"]).single())
            orphans = [dict(r) for r in session.run(ORPHANS)]
            print(json.dumps({"summary": summary, "orphans": orphans}, ensure_ascii=False, indent=2, default=str))
    finally:
        driver.close()


if __name__ == "__main__":
    main()
