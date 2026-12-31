"""추출 모듈 공통 헬퍼: 스키마 enum, source_ref/evidence 빌더, ID 생성.

출력은 data/data_extraction/extraction_result.schema.json 를 따른다.
"""
from __future__ import annotations

import json
import re

from . import source_meta as SM

SOURCE_META_FIELDS = ("law_name", "notice_no", "effective_from", "effective_from_basis")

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

# 관계 방향(주어 타입 → 목적어 타입). 기준: 도메인 온톨로지 설계서 v1.1 §5 '관계 정의 및 카디널리티'.
# 온톨로지와 다른 점(프로젝트 확장, 그래프 스키마 설계서 v1.2 §3.4에 기록):
#   - CONTAINS_EXPRESSION·GROUNDED_IN·CLASSIFIED_AS 의 주어에 EnforcementAction(식품안전나라 처분 = 사례) 허용
RELATION_ENDPOINTS: dict[str, tuple[frozenset, frozenset]] = {
    "MANUFACTURES": (frozenset({"Company"}), frozenset({"Product"})),
    "CONTAINS": (frozenset({"Product"}), frozenset({"Ingredient"})),
    "HAS_CLAIM": (frozenset({"Ingredient", "Advertisement"}), frozenset({"FunctionalClaim", "AdvertisementClaim"})),
    "ALLOWS": (frozenset({"FunctionalClaim"}), frozenset({"AllowedPhrase"})),
    "ADVERTISED_AS": (frozenset({"Product"}), frozenset({"Advertisement"})),
    "INDICATES_RISK_OF": (frozenset({"AdvertisementClaim"}), frozenset({"ViolationType"})),
    "DETERMINES": (frozenset({"ReviewDecision"}), frozenset({"ViolationType"})),
    "DEFINED_BY": (frozenset({"ViolationType"}), frozenset({"LegalProvision"})),
    "SUPPORTED_BY": (frozenset({"ReviewDecision"}), frozenset({"Evidence"})),
    "EVIDENCE_FROM": (frozenset({"Evidence"}), frozenset({"LegalProvision", "LegalDocument"})),
    "HAS_LEGAL_REVIEW": (frozenset({"ReviewDecision"}), frozenset({"LegalReview"})),
    "REQUIRES_FOLLOW_UP": (frozenset({"LegalReview"}), frozenset({"FollowUpTask"})),
    "GENERATES_TASK": (frozenset({"ReviewDecision"}), frozenset({"FollowUpTask"})),
    "PART_OF": (frozenset({"LegalProvision"}), frozenset({"LegalDocument"})),
    "ISSUED_FOR": (frozenset({"EnforcementAction"}), frozenset({"Advertisement", "Company"})),
    "REVIEWED_AS": (frozenset({"Advertisement"}), frozenset({"ReviewDecision"})),
    "ANALYZES": (frozenset({"ReviewDecision"}), frozenset({"AdvertisementClaim"})),
    "PRODUCES": (frozenset({"ReviewRun"}), frozenset({"ReviewDecision"})),
    "CONTAINS_EXPRESSION": (frozenset({"Case", "EnforcementAction"}), frozenset({"AdvertisementClaim"})),
    "CLASSIFIED_AS": (frozenset({"Case", "EnforcementAction"}), frozenset({"ViolationType"})),
    "GROUNDED_IN": (frozenset({"Case", "EnforcementAction"}), frozenset({"LegalProvision"})),
}
# HAS_CLAIM 은 두 쌍만 허용한다(Ingredient→FunctionalClaim, Advertisement→AdvertisementClaim).
_PAIR_ONLY = {"HAS_CLAIM": {("Ingredient", "FunctionalClaim"), ("Advertisement", "AdvertisementClaim")}}
assert set(RELATION_ENDPOINTS) == PREDICATES


def endpoint_ok(predicate: str, subject_type: str | None, object_type: str | None) -> bool:
    """술어의 주어·목적어 타입과 방향이 온톨로지 정의에 맞는지."""
    if predicate in _PAIR_ONLY:
        return (subject_type, object_type) in _PAIR_ONLY[predicate]
    subjects, objects = RELATION_ENDPOINTS[predicate]
    return subject_type in subjects and object_type in objects


def relation_signatures() -> list[str]:
    """프롬프트·문서용 'PRED: 주어 → 목적어' 목록."""
    out = []
    for pred in sorted(RELATION_ENDPOINTS):
        if pred in _PAIR_ONLY:
            out.extend(f"{pred}: {s} → {o}" for s, o in sorted(_PAIR_ONLY[pred]))
        else:
            s, o = RELATION_ENDPOINTS[pred]
            out.append(f"{pred}: {' | '.join(sorted(s))} → {' | '.join(sorted(o))}")
    return out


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
    for k in ("article", "article_sub", "paragraph", "item", "item_sub", "subitem"):
        if chunk.get(k) is not None:
            ref[k] = chunk[k]
    # 출처 추적: 법령명·고시(공포)번호·시행일(+근거). 법령·고시가 아닌 문서는 모두 null.
    meta = SM.for_document(chunk["document_id"])
    if meta:
        for k in SOURCE_META_FIELDS:
            ref[k] = meta.get(k)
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
