"""추출 모듈 공통 헬퍼: 스키마 enum, source_ref/evidence 빌더, ID 생성.

출력은 data/data_extraction/extraction_result.schema.json 를 따른다.
"""
from __future__ import annotations

import json
import re

SCHEMA_VERSION = "0.1.0"

ENTITY_TYPES = {
    "Company", "Product", "Ingredient", "FunctionalClaim", "AllowedPhrase",
    "Advertisement", "AdvertisementClaim", "ViolationType", "LegalDocument",
    "LegalProvision", "Case", "ReviewRun", "ReviewDecision", "LegalReview",
    "FollowUpTask", "EnforcementAction",
}
PREDICATES = {
    "MANUFACTURES", "CONTAINS", "HAS_CLAIM", "ALLOWS", "ADVERTISED_AS",
    "INDICATES_RISK_OF", "DETERMINES", "DEFINED_BY", "SUPPORTED_BY", "EVIDENCE_FROM",
    "HAS_LEGAL_REVIEW", "REQUIRES_FOLLOW_UP", "GENERATES_TASK", "PART_OF", "ISSUED_FOR",
    "REVIEWED_AS", "ANALYZES", "PRODUCES", "CONTAINS_EXPRESSION", "CLASSIFIED_AS", "GROUNDED_IN",
}


def source_ref(chunk: dict) -> dict:
    """청크에서 스키마 source_ref 를 만든다(R1: chunk_id/span 보존)."""
    ref = {
        "document_id": chunk["document_id"],
        "chunk_id": chunk["chunk_id"],
        "chunk_type": chunk.get("chunk_type", "record"),
        "source_path": chunk.get("source_path"),
        "source_page": chunk.get("source_page"),
        "source_span": chunk.get("source_span"),
    }
    for k in ("article", "paragraph", "item", "subitem"):
        if chunk.get(k) is not None:
            ref[k] = chunk[k]
    return ref


def evidence(src: dict, quote: str, evidence_type: str, supports: str) -> dict:
    return {"source": src, "quote": quote[:500] or "-", "evidence_type": evidence_type, "supports": supports}


def entity(entity_id, entity_type, mention, *, normalized_value=None, official_id=None,
           attributes=None, extraction_status="source_confirmed", review_status="not_reviewed",
           evidence_list=None) -> dict:
    assert entity_type in ENTITY_TYPES, entity_type
    return {
        "entity_id": entity_id,
        "entity_type": entity_type,
        "mention": mention,
        "normalized_value": normalized_value,
        "official_id": official_id,
        "attributes": attributes or {},
        "extraction_status": extraction_status,
        "review_status": review_status,
        "evidence": evidence_list or [],
    }


def relationship(rel_id, subject_id, predicate, object_id, *, relationship_status,
                 evidence_type, extraction_method, review_status="not_reviewed",
                 confidence=None, evidence_list=None) -> dict:
    assert predicate in PREDICATES, predicate
    rel = {
        "relationship_id": rel_id,
        "subject_id": subject_id,
        "predicate": predicate,
        "object_id": object_id,
        "relationship_status": relationship_status,
        "evidence_type": evidence_type,
        "extraction_method": extraction_method,
        "review_status": review_status,
        "evidence": evidence_list or [],
    }
    if confidence is not None:
        rel["confidence"] = confidence
    return rel


def result(chunk: dict, extraction_id: str, entities: list, relationships: list, notes=None) -> dict:
    rel_result = "found" if relationships else ("none_found" if entities else "not_evaluated")
    out = {
        "schema_version": SCHEMA_VERSION,
        "extraction_id": extraction_id,
        "source": source_ref(chunk),
        "relationship_result": rel_result,
        "entities": entities,
        "relationships": relationships,
    }
    if notes:
        out["notes"] = notes
    return out


_slug_re = re.compile(r"[^0-9A-Za-z가-힣]+")


def slug(text: str, maxlen: int = 40) -> str:
    s = _slug_re.sub("-", (text or "").strip()).strip("-")
    return s[:maxlen] or "x"


def record_fields(chunk: dict) -> dict:
    """record 청크의 원본 필드. top-level original_fields 우선, 없으면 text(JSON) 파싱."""
    if isinstance(chunk.get("original_fields"), dict):
        return chunk["original_fields"]
    text = (chunk.get("text") or "").strip()
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except Exception:
            return {}
        if isinstance(obj.get("original_fields"), dict):
            return obj["original_fields"]
        return obj
    return {}
