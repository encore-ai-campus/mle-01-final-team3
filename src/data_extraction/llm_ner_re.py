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

# 텍스트에서 뽑지 않는 개체: 심의 실행·판단·법무 검토·후속 업무는 백엔드 원장이 만든다.
BACKEND_ONLY = {"ReviewRun", "ReviewDecision", "LegalReview", "FollowUpTask"}
LLM_ENTITY_TYPES = C.ENTITY_TYPES - BACKEND_ONLY
ENTITY_ENUM = sorted(LLM_ENTITY_TYPES)
PRED_ENUM = sorted(p for p, (s, o) in C.RELATION_ENDPOINTS.items() if s & LLM_ENTITY_TYPES and o & LLM_ENTITY_TYPES)

# 개체 유형 정의와 반례(품질 검증 2026-12-01 오류 분석 A3 반영: 섭취 주의사항→광고 표현, 원료→제품,
# 섭취량→원료, 용어 정의→위반 유형, 일반명사→업체 로 잘못 뽑던 사례)
ENTITY_GUIDE = """개체 유형 정의(정의에 맞지 않으면 뽑지 않는다):
- Company: 실제 업체의 상호. 예) (주)한국인삼공사. 아님) 제조업자, 영업자, 수입자 같은 일반명사.
- Product: 특정 상품의 제품명. 아님) 원료·성분·기능성 원료명(→ Ingredient), 식품 유형명(일반식품, 건강기능식품).
- Ingredient: 식품 원료·성분·기능성 원료·식품첨가물의 이름. 예) 홍삼, 구아검, 구기자나무뿌리껍질추출분말.
  아님) 섭취량·함량(800 mg/일, 1일 2회), 비료·토양개량제·농자재, 식품 유형명.
- FunctionalClaim: 원료에 인정된 기능성 내용 문구. 예) 체지방 감소에 도움을 줄 수 있음.
- AllowedPhrase: 규정이 사용을 허용한 표시·광고 문구.
- Advertisement: 특정 광고물(게시물·방송·지면).
- AdvertisementClaim: 광고에 쓰인 문구, 또는 사례가 광고 문구로 제시한 표현(보통 따옴표 안). 예) '치매예방', '면역력 강화'.
  아님) 섭취 시 주의사항·경고문(예: 임산부는 섭취에 주의), 용어 정의문, 제도·절차 설명, 표 머리글.
- ViolationType: 부당 표시·광고의 유형(예: 질병의 예방·치료에 효능이 있는 것으로 인식할 우려가 있는 광고).
  아님) 일반 용어나 개념의 정의(예: 위해요소, 영양성분).
- LegalDocument: 법령·고시·규정의 이름. 예) 식품위생법, 건강기능식품의 기준 및 규격.
- LegalProvision: 조항 번호(제N조, 제N조제M항, 별표 N). 아님) 조항 번호가 없는 일반 문구.
  본문 조항 인용은 법령명과 조항 번호를 나눠 적는다(팀 결정 2026-12-02): "「식품위생법」 제4조" →
  LegalDocument "식품위생법" + LegalProvision "제4조" + 관계 LegalProvision -PART_OF-> LegalDocument.
  '법 제23조'·'같은 법 제5조'처럼 법령명 없이 지시어로 가리키면 LegalProvision 만 둔다(mention 은 원문 그대로).
- Case: 위반·처분 사례 자체. EnforcementAction: 행정기관의 처분(영업정지·과징금 등).
수수료표·서식·일정 안내처럼 위 정의에 맞는 개체가 없는 텍스트는 entities 와 relationships 를 빈 배열로 둔다.
"""

SYSTEM_PROMPT = (
    "너는 한국 식품 표시·광고 규제 텍스트(고시·해설서·사례)에서 지식그래프용 개체와 관계를 추출한다.\n"
    f"개체 타입은 다음만 사용한다: {', '.join(ENTITY_ENUM)}.\n"
    + ENTITY_GUIDE
    + f"관계 술어는 다음만 사용한다: {', '.join(PRED_ENUM)}.\n"
    "관계 방향은 아래 '술어: 주어 타입 → 목적어 타입'만 허용한다(주체에서 대상으로). 다른 방향·타입 조합은 만들지 않는다.\n"
    + "".join(f"- {sig}\n" for sig in C.relation_signatures() if sig.split(":")[0] in PRED_ENUM)
    + "규칙:\n"
    "1. 반드시 제공된 텍스트에 실제로 나타난 내용만 추출한다. 추론으로 없는 개체를 만들지 않는다.\n"
    "2. 각 개체·관계에는 원문에서 그대로 복사한 evidence_quote(짧은 구절)를 넣는다.\n"
    "3. 광고의 법 위반을 확정하지 않는다. 분류·연결은 후보로만 제시한다.\n"
    "4. 관계가 없으면 relationships 는 빈 배열로 둔다.\n"
    "5. 유형이 애매하면 뽑지 않는다(재현율보다 정밀도 우선).\n"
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


def provision_label(c: dict) -> str:
    """인용 dict → 조항 번호 표기(제N조의M제P항제I호X목)."""
    out = f"제{c['article']}조" + (f"의{c['article_sub']}" if c.get("article_sub") else "")
    out += f"제{c['paragraph']}항" if c.get("paragraph") else ""
    out += f"제{c['item']}호" if c.get("item") else ""
    return out + (f"{c['subitem']}목" if c.get("subitem") else "")


def citation_structure(text: str, src: dict, cid: str) -> tuple[list, list, dict, dict]:
    """본문 조항 인용 → LegalDocument + LegalProvision + PART_OF(팀 결정 2026-12-02, 라벨링 기준 v2 §4.1-6).

    LLM 은 법령명과 조항을 엉뚱하게 잇는 일이 있어(품질 검증 2026-12-02) 인용 구조는 규칙 파서로 만든다.
    법령명이 '법'·'같은 법' 같은 지시어면 LegalProvision 만 둔다(mention '법 제23조').
    반환: (개체, 관계, 조 번호(article, article_sub) → 조항 ID, 법령명 키 → 문서 ID)
    """
    from . import legal_parser as L
    entities, rels, by_article, by_law = [], [], {}, {}
    for k, c in enumerate(L.dedupe_citations(L.parse_citations(text)), start=1):
        raw = c.get("law_name") or ""
        law = N.resolve_law_name(raw) if raw else None
        label = provision_label(c)
        if law is None and N.is_law_referent(raw):
            label = f"{raw.split()[-1]} {label}"
        elif law is None:
            continue    # 법령명을 판독할 수 없는 인용은 LLM 결과에 맡긴다
        pid = N.canonical_id("LegalProvision", source_scope_key=N.source_scope_key(
            src["document_id"], cid, f"citation:{k:02d}"))[0]
        entities.append(C.entity(pid, "LegalProvision", label, normalized_value=label,
                                 attributes={"law_name_raw": N.clean_text(raw), "law_name": law,
                                             **{f"citation_{x}": c.get(x) for x in
                                                ("article", "article_sub", "paragraph", "item", "subitem")}},
                                 extraction_status="uncertain", review_status="pending",
                                 evidence_list=[C.evidence(src, label, "direct_text", "entity_mention")]))
        by_article.setdefault((c["article"], c.get("article_sub")), pid)
        if law is None:
            continue
        key = law
        if key not in by_law:
            did = N.canonical_id("LegalDocument", source_scope_key=N.source_scope_key(
                src["document_id"], cid, f"citation-law:{len(by_law) + 1:02d}"))[0]
            by_law[key] = did
            entities.append(C.entity(did, "LegalDocument", law, normalized_value=law,
                                     attributes={"law_name_raw": N.clean_text(raw)},
                                     extraction_status="uncertain", review_status="pending",
                                     evidence_list=[C.evidence(src, law, "direct_text", "entity_mention")]))
        rels.append(C.relationship(
            f"rel:part_of:{cid}:c{k:02d}", pid, "PART_OF", by_law[key],
            relationship_status="system_candidate", evidence_type="direct_text",
            extraction_method="rule_mapping", review_status="pending",
            evidence_list=[C.evidence(src, f"{law} {label}", "direct_text", "relationship")]))
    return entities, rels, by_article, by_law


def resolve_exact_legal_entities(record: dict) -> dict:
    """유일한 법령 문맥·조항 색인·문서 판본이 함께 맞는 후보에만 공식 키를 붙인다."""
    from . import legal_parser as L, provision_index as PI

    entities = record.get("entities", [])
    laws = {N.resolve_law_name(e.get("mention")) for e in entities
            if e.get("entity_type") == "LegalDocument"}
    laws.discard(None)
    if len(laws) != 1:
        return record
    law = next(iter(laws))
    index = PI.load()
    matches = []
    for entity in entities:
        if entity.get("entity_type") != "LegalProvision" or entity.get("official_id"):
            continue
        citations = L.parse_citations(entity.get("mention") or "")
        if len(citations) != 1:
            continue
        resolved = L.resolve_citation(citations[0], context_law=law)
        if resolved["resolution"] != "resolved":
            continue
        hits = index["provisions"].get(resolved["citation_key"], [])
        if len(hits) != 1:
            continue
        hit = hits[0]
        if index["documents"].get(hit["document_id"], {}).get("law_name") != law:
            continue
        matches.append((entity, hit, resolved["citation_key"]))
    if not matches:
        return record
    for entity, hit, citation_key in matches:
        entity["official_id"] = hit["provision_id"]
        entity.setdefault("attributes", {}).update(
            provision_id=hit["provision_id"], document_id=hit["document_id"],
            citation_key=citation_key)
    document_ids = {hit["document_id"] for _, hit, _ in matches}
    if len(document_ids) == 1:
        document_id = next(iter(document_ids))
        for entity in entities:
            if entity.get("entity_type") == "LegalDocument" and not entity.get("official_id") \
                    and N.resolve_law_name(entity.get("mention")) == law:
                entity["official_id"] = document_id
                entity.setdefault("attributes", {})["document_id"] = document_id
    return record


def _to_result(chunk: dict, llm: LLMExtraction) -> dict:
    """LLM 출력 → 스키마 레코드. 환각 가드: quote 가 원문에 없으면 버린다.

    본문 조항 인용은 규칙 파서(citation_structure)가 만든 개체로 대신한다. LLM 이 낸 같은 조·법령 개체는
    규칙 개체로 바꿔 잇고, LLM 의 PART_OF 는 버린다.
    """
    from . import legal_parser as L
    text = chunk.get("text", "")
    src = C.source_ref(chunk)
    cid = chunk["chunk_id"]
    cit_ents, cit_rels, by_article, by_law = citation_structure(text, src, cid)
    temp_to_id: dict[str, str] = {}
    temp_to_type: dict[str, str] = {}
    entities = list(cit_ents)
    for i, e in enumerate(llm.entities, start=1):
        if e.entity_type not in LLM_ENTITY_TYPES:
            continue
        if e.evidence_quote and e.evidence_quote[:30] not in text:
            continue  # 근거가 원문에 없음 → 환각으로 버림
        replaced = None
        if e.entity_type == "LegalProvision":
            m = L.ARTICLE_RE.search(e.mention or "")
            if m:
                replaced = by_article.get((int(m.group(1)), int(m.group(2)) if m.group(2) else None))
        elif e.entity_type == "LegalDocument":
            law = N.resolve_law_name(e.mention)
            replaced = by_law.get(law) if law else None
        if replaced:
            temp_to_id[e.temp_id] = replaced
            temp_to_type[e.temp_id] = e.entity_type
            continue
        eid = N.canonical_id(e.entity_type, source_scope_key=N.source_scope_key(
            src["document_id"], cid, f"entity:{i:02d}"))[0]
        temp_to_id[e.temp_id] = eid
        temp_to_type[e.temp_id] = e.entity_type
        entities.append(C.entity(
            eid, e.entity_type, e.mention, normalized_value=e.normalized_value,
            extraction_status="uncertain", review_status="pending",
            evidence_list=[C.evidence(src, e.evidence_quote or e.mention, "direct_text", "entity_mention")],
        ))
    relationships = list(cit_rels)
    for j, r in enumerate(llm.relationships, start=1):
        if r.predicate not in C.PREDICATES:
            continue
        if r.predicate == "PART_OF" and cit_rels:
            continue  # 인용 구조는 규칙 파서 결과를 쓴다
        if r.subject not in temp_to_id or r.object not in temp_to_id:
            continue
        if not C.endpoint_ok(r.predicate, temp_to_type[r.subject], temp_to_type[r.object]):
            continue  # 온톨로지에 없는 방향·타입 조합(예: Advertisement-ADVERTISED_AS->Product) → 버림
        if r.evidence_quote and r.evidence_quote[:30] not in text:
            continue
        relationships.append(C.relationship(
            f"rel:{r.predicate.lower()}:{cid}:{j:02d}", temp_to_id[r.subject], r.predicate, temp_to_id[r.object],
            relationship_status="system_candidate", evidence_type="model_inference",
            extraction_method="model_extraction", review_status="pending", confidence=0.5,
            evidence_list=[C.evidence(src, r.evidence_quote or r.predicate, "direct_text", "relationship")],
        ))
    result = C.result(chunk, f"ex-llm-{cid}", entities, relationships,
                      notes=["풀 LLM NER/RE 결과(model_inference). 후보이며 사람 확정 아님(pending)."])
    return resolve_exact_legal_entities(result)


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
