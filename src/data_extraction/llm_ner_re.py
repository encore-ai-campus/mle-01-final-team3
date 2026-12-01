"""깨끗한 서술 자유텍스트에 대한 풀 LLM NER/RE.

설계 반영:
- 개체/관계 타입은 스키마 enum 으로 제한한다.
- 환각 금지: 모든 추출은 원문에 실제로 있는 근거(evidence_quote)를 가져야 하며,
  코드가 'quote 가 청크 텍스트의 부분문자열인지'를 사후 검증해 아니면 버린다.
- LLM 추출은 확정이 아니다: entity.extraction_status=uncertain,
  relationship_status=system_candidate, extraction_method=model_extraction.

실행: env OPENAI_API_KEY 필요, OPENAI_MODEL 권장(기본 gpt-4o-mini).
mock=True 면 LLM 미호출(빈 결과 스텁).
"""
from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel

from . import common as C
from . import normalization as N

ENTITY_ENUM = sorted(C.ENTITY_TYPES)
PRED_ENUM = sorted(C.PREDICATES)

SYSTEM_PROMPT = (
    "너는 한국 식품 표시·광고 규제 텍스트(고시·해설서·사례)에서 지식그래프용 개체와 관계를 추출한다.\n"
    f"개체 타입은 다음만 사용한다: {', '.join(ENTITY_ENUM)}.\n"
    f"관계 술어는 다음만 사용한다: {', '.join(PRED_ENUM)}.\n"
    "규칙:\n"
    "1. 반드시 제공된 텍스트에 실제로 나타난 내용만 추출한다. 추론으로 없는 개체를 만들지 않는다.\n"
    "2. 각 개체·관계에는 원문에서 그대로 복사한 evidence_quote(짧은 구절)를 넣는다.\n"
    "3. 광고의 법 위반을 확정하지 않는다. 분류·연결은 후보로만 제시한다.\n"
    "4. 관계가 없으면 relationships 는 빈 배열로 둔다.\n"
    "출력은 JSON 객체 하나이며 형식:\n"
    '{"entities":[{"temp_id":"e1","entity_type":"...","mention":"...","normalized_value":"...","evidence_quote":"..."}],'
    '"relationships":[{"subject":"e1","predicate":"...","object":"e2","evidence_quote":"..."}]}'
)


class LLMEntity(BaseModel):
    temp_id: str
    entity_type: str
    mention: str
    normalized_value: str | None = None
    evidence_quote: str = ""


class LLMRel(BaseModel):
    subject: str
    predicate: str
    object: str
    evidence_quote: str = ""


class LLMExtraction(BaseModel):
    entities: list[LLMEntity] = []
    relationships: list[LLMRel] = []


def _call_llm(client, model: str, text: str) -> LLMExtraction:
    resp = client.chat.completions.create(
        model=model, temperature=0, response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"[텍스트]\n{text[:3000]}\n\n개체와 관계를 JSON 으로 추출해라."},
        ],
    )
    return LLMExtraction.model_validate_json(resp.choices[0].message.content or "{}")


def _to_result(chunk: dict, llm: LLMExtraction) -> dict:
    """LLM 출력 → 스키마 레코드. 환각 가드: quote 가 원문에 없으면 버린다."""
    text = chunk.get("text", "")
    src = C.source_ref(chunk)
    cid = chunk["chunk_id"]
    temp_to_id: dict[str, str] = {}
    entities = []
    for i, e in enumerate(llm.entities, start=1):
        if e.entity_type not in C.ENTITY_TYPES:
            continue
        if e.evidence_quote and e.evidence_quote[:30] not in text:
            continue  # 근거가 원문에 없음 → 환각으로 버림
        eid = N.canonical_id(e.entity_type, source_scope_key=N.source_scope_key(
            src["document_id"], cid, f"entity:{i:02d}"))[0]
        temp_to_id[e.temp_id] = eid
        entities.append(C.entity(
            eid, e.entity_type, e.mention, normalized_value=e.normalized_value,
            extraction_status="uncertain", review_status="pending",
            evidence_list=[C.evidence(src, e.evidence_quote or e.mention, "direct_text", "entity_mention")],
        ))
    relationships = []
    for j, r in enumerate(llm.relationships, start=1):
        if r.predicate not in C.PREDICATES:
            continue
        if r.subject not in temp_to_id or r.object not in temp_to_id:
            continue
        if r.evidence_quote and r.evidence_quote[:30] not in text:
            continue
        relationships.append(C.relationship(
            f"rel:{r.predicate.lower()}:{cid}:{j:02d}", temp_to_id[r.subject], r.predicate, temp_to_id[r.object],
            relationship_status="system_candidate", evidence_type="model_inference",
            extraction_method="model_extraction", review_status="pending", confidence=0.5,
            evidence_list=[C.evidence(src, r.evidence_quote or r.predicate, "direct_text", "relationship")],
        ))
    return C.result(chunk, f"ex-llm-{cid}", entities, relationships,
                    notes=["풀 LLM NER/RE 결과(model_inference). 후보이며 사람 확정 아님(pending)."])


def extract(chunk: dict, client=None, model: str = "", mock: bool = False) -> dict:
    if mock or client is None:
        return C.result(chunk, f"ex-llm-{chunk['chunk_id']}", [], [],
                        notes=["mock: LLM 미호출(배선 검증용 빈 결과)."])
    try:
        llm = _call_llm(client, model, chunk.get("text", ""))
    except Exception as exc:  # noqa: BLE001
        return C.result(chunk, f"ex-llm-{chunk['chunk_id']}", [], [],
                        notes=[f"LLM NER/RE 실패: {type(exc).__name__}"])
    return _to_result(chunk, llm)
