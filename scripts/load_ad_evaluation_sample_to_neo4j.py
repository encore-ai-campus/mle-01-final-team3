"""Build the evaluation sample from extraction_result and load/verify Neo4j.

- 입력: 파이프라인이 낸 extraction_result (손 추출 금지)
- 다중 AdvertisementClaim 지원(한 청크에 표현이 여러 개여도 모두 보존)
- 적재 전 uniqueness 제약 생성, MERGE로 멱등 적재, UNVERIFIED 기본
- Advertisement 키 = advertisement_id (Neo4j 스키마 설계서 v1.1 §2·§7).
  백엔드 광고는 review_id(revw_NNN), 평가 샘플은 AD-EVAL-…, CQ 픽스처는 AD-TEST-… 로 접두어가 달라 충돌하지 않는다.
  평가 샘플은 백엔드 원장에 없으므로 review_id 는 비우고 ad_source='evaluation_sample' 로 구분한다.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from dotenv import load_dotenv
from neo4j import GraphDatabase, TrustAll

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGET = "fc1959b68d6d1e90:PG012:S0039"
UNKNOWN = "미확인"
DEFAULT_SAMPLE = ROOT / "data" / "data_evaluation" / "발표용_실제광고_평가샘플.json"
DEFAULT_CHUNK = ROOT / "data" / "data_chunking" / "structured_chunks.jsonl"
DEFAULT_EXTRACTION = ROOT / "data" / "data_extraction" / "extraction_result_ad_eval_fc1959b68d6d1e90_pg012_s0039.json"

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
            "violation_type_code": value("ViolationType"),
            "violation_type_name": mention("ViolationType"),
            "legal_provision": value("LegalProvision"),
            "claims": [{"expression": c["expression"], "quote": c["quote"],
                        "quote_matches_source": c["quote_matches_source"], "verification_status": c["verification_status"]}
                       for c in claims],
            "overall_verification": "UNVERIFIED" if any(c["verification_status"] != "CONFIRMED" for c in claims) or not claims else "CONFIRMED",
            "reason": "OCR 캡션 경로는 광고 표현만 후보로 추출하며, 광고 ID·위반 코드·근거 조항은 생성하지 않아 미확인으로 보존",
        },
        "claims": claims,
        "evidence": [{"evidence_id": c["evidence_id"], "predicate": "AdvertisementClaim source trace",
                      "source_chunk_id": sid, "quote": c["quote"], "verification_status": c["verification_status"]} for c in claims],
        "neo4j_load_policy": {"create_confirmed_risk_edge": False, "create_confirmed_legal_edge": False},
        "extraction": {"result_record": result},
    }


def extract(chunk_path: Path, extraction_path: Path, output_path: Path, target: str = DEFAULT_TARGET) -> dict:
    with chunk_path.open(encoding="utf-8") as fh:
        for line in fh:
            if target not in line:
                continue
            chunk = json.loads(line)
            if chunk.get("chunk_id") == target:
                sample = make_sample(chunk, extraction_for(extraction_path, target))
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                return sample
    raise LookupError(f"Final chunk not found: {target}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--extract", action="store_true")
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--no-load", action="store_true", help="샘플만 생성/검증, Neo4j 적재 안 함")
    parser.add_argument("--sample", type=Path, default=DEFAULT_SAMPLE)
    parser.add_argument("--chunk", type=Path, default=DEFAULT_CHUNK)
    parser.add_argument("--extraction", type=Path, default=DEFAULT_EXTRACTION)
    parser.add_argument("--chunk-id", default=DEFAULT_TARGET, help="--extract 로 샘플을 만들 대상 청크 ID")
    args = parser.parse_args()

    def from_root(path: Path) -> Path:
        return path.resolve() if path.is_absolute() else (ROOT / path).resolve()

    sample_path, extraction_path, chunk_path = from_root(args.sample), from_root(args.extraction), from_root(args.chunk)

    if args.extract:
        extract(chunk_path, extraction_path, sample_path, args.chunk_id)
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    # 이전 형식 샘플(advertisement_id='미확인')도 스키마 키로 읽는다
    if sample.get("advertisement_id") in (None, "", UNKNOWN):
        sample["advertisement_id"] = sample["sample_id"]
    sample.setdefault("review_id", None)
    sample.setdefault("ad_source", "evaluation_sample")
    if args.no_load:
        print(json.dumps({"sample": sample_path.name, "claims": [c["expression"] for c in sample.get("claims", [])]}, ensure_ascii=False, indent=2))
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
                session.run(LOAD, **params).consume()
                session.run(LOAD, **params).consume()  # 재적재(멱등 확인)
            summary = dict(session.run(VERIFY, adid=params["adid"]).single())
            orphans = [dict(r) for r in session.run(ORPHANS)]
            print(json.dumps({"summary": summary, "orphans": orphans}, ensure_ascii=False, indent=2, default=str))
    finally:
        driver.close()


if __name__ == "__main__":
    main()
