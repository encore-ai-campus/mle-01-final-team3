"""구조화 레코드 → 개체·관계 결정론 매핑(LLM 미사용).

처리 종류:
- enforcement       : 식품안전나라 위반/처분 레코드 → EnforcementAction + Company + LegalProvision
- product           : 건기식/일반식품 제품 레코드 → Product + Company + Ingredient
- raw_material      : 식품원료 레코드 → Ingredient (관계 없음)
- functional_ingredient : 개별인정 기능성원료 → Ingredient + FunctionalClaim

설계 규칙 반영:
- 같은 레코드 내 필드 연결은 source_confirmed (extraction_examples 시나리오 1·3).
- 단, BSSH_NM 만으로 제조 역할을 확정하지 않는다 → MANUFACTURES 는 system_candidate/pending.
"""
from __future__ import annotations

import re

from . import common as C
from . import legal_parser as L


def detect_kind(chunk: dict, fields: dict) -> str | None:
    if not fields:
        return None
    rt = chunk.get("record_type")
    if "VILTCN" in fields or "LAWORD_CD_NM" in fields or "DSPS_TYPECD_NM" in fields:
        return "enforcement"
    if rt in ("product", "product_with_raw_materials"):
        return "product"
    if rt == "raw_material":
        return "raw_material"
    if "HF_FNCLTY_MTRAL_RCOGN_NO" in fields or ("PRIMARY_FNCLTY" in fields and "RAWMTRL_NM" in fields):
        return "functional_ingredient"
    if "RPRSNT_RAWMTRL_NM" in fields:
        return "raw_material"
    if "PRDLST_REPORT_NO" in fields:
        return "product"
    return None


def _split_ingredients(raw: str) -> list[str]:
    parts = re.split(r"[,;/]", raw or "")
    out = []
    for p in parts:
        p = p.strip().strip("()")
        if p and len(p) <= 40:
            out.append(p)
    return out


def _enforcement(chunk, fields, src) -> dict:
    cid = chunk["chunk_id"]
    seq = str(fields.get("DSPSDTLS_SEQ") or cid)
    quote = chunk.get("text", "")[:400]
    ent = []
    rels = []
    ea_id = f"enforcement:{seq}"
    ent.append(C.entity(
        ea_id, "EnforcementAction", fields.get("DSPSCN") or fields.get("DSPS_TYPECD_NM") or "처분",
        normalized_value=fields.get("DSPS_TYPECD_NM"), official_id=seq,
        attributes={k: fields[k] for k in ("DSPS_TYPECD_NM", "DSPS_DCSNDT", "VILTCN", "DSPS_INSTTCD_NM", "INDUTY_CD_NM") if fields.get(k)},
        evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")],
    ))
    comp_name = fields.get("PRCSCITYPOINT_BSSHNM")
    if comp_name:
        lcns = fields.get("LCNS_NO")
        comp_id = f"company:{lcns}" if lcns else f"company:{C.slug(comp_name)}"
        ent.append(C.entity(
            comp_id, "Company", comp_name, normalized_value=comp_name, official_id=lcns,
            attributes={k: fields[k] for k in ("INDUTY_CD_NM", "ADDR") if fields.get(k)},
            evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")],
        ))
        rels.append(C.relationship(
            f"rel:issued-for:{ea_id}:{comp_id}", ea_id, "ISSUED_FOR", comp_id,
            relationship_status="source_confirmed", evidence_type="structured_field",
            extraction_method="structured_field_mapping",
            evidence_list=[C.evidence(src, quote, "structured_field", "relationship")],
        ))
    # 근거 법령: LAWORD_CD_NM / VILTCN 에서 인용 파싱
    law_text = " ".join(str(fields.get(k, "")) for k in ("LAWORD_CD_NM", "VILTCN"))
    for cit in L.dedupe_citations(L.parse_citations(law_text))[:3]:
        prov = L.provision_entity(cit, src, law_text[:300], from_citation=True)
        if prov["entity_id"] not in {e["entity_id"] for e in ent}:
            ent.append(prov)
        rels.append(C.relationship(
            f"rel:grounded-in:{ea_id}:{prov['entity_id']}", ea_id, "GROUNDED_IN", prov["entity_id"],
            relationship_status="source_confirmed", evidence_type="structured_field",
            extraction_method="rule_mapping",
            evidence_list=[C.evidence(src, law_text[:300], "structured_field", "relationship")],
        ))
    return C.result(chunk, f"ex-enforcement-{cid}", ent, rels)


def _product(chunk, fields, src) -> dict:
    cid = chunk["chunk_id"]
    quote = chunk.get("text", "")[:400]
    report = str(fields.get("PRDLST_REPORT_NO") or chunk.get("original_id") or cid)
    confirmed = chunk.get("link_status") == "confirmed_from_same_record_product_raw_material_fields"
    prod_id = f"product:{report}"
    ent = [C.entity(
        prod_id, "Product", fields.get("PRDLST_NM") or "(제품)",
        normalized_value=fields.get("PRDLST_NM"), official_id=report,
        attributes={k: fields[k] for k in ("PRDLST_DCNM", "PRDLST_CDNM", "PRIMARY_FNCLTY", "PRDT_SHAP_CD_NM") if fields.get(k)},
        evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")],
    )]
    rels = []
    bssh = fields.get("BSSH_NM")
    if bssh:
        lcns = fields.get("LCNS_NO")
        comp_id = f"company:{lcns}" if lcns else f"company:{C.slug(bssh)}"
        ent.append(C.entity(
            comp_id, "Company", bssh, normalized_value=bssh, official_id=lcns,
            evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")],
        ))
        # 설계: BSSH_NM 만으로 역할 확정 금지 → system_candidate/pending
        rels.append(C.relationship(
            f"rel:manufactures:{comp_id}:{prod_id}", comp_id, "MANUFACTURES", prod_id,
            relationship_status="system_candidate", evidence_type="structured_field",
            extraction_method="structured_field_mapping", review_status="pending", confidence=0.6,
            evidence_list=[C.evidence(src, quote, "structured_field", "relationship")],
        ))
    raw = fields.get("RAWMTRL_NM") or ""
    for idx, name in enumerate(_split_ingredients(raw), start=1):
        ing_id = f"ingredient:{report}:raw-{idx:02d}"
        ent.append(C.entity(
            ing_id, "Ingredient", name, normalized_value=name,
            attributes={"identity_scope": "product_record_mention"},
            evidence_list=[C.evidence(src, f'"RAWMTRL_NM": "{raw[:200]}"', "structured_field", "entity_mention")],
        ))
        rels.append(C.relationship(
            f"rel:contains:{report}:raw-{idx:02d}", prod_id, "CONTAINS", ing_id,
            relationship_status="source_confirmed" if confirmed else "system_candidate",
            evidence_type="structured_field", extraction_method="structured_field_mapping",
            review_status="not_reviewed" if confirmed else "pending",
            evidence_list=[C.evidence(src, f'"RAWMTRL_NM": "{raw[:200]}"', "structured_field", "relationship")],
        ))
    return C.result(chunk, f"ex-product-{cid}", ent, rels)


def _raw_material(chunk, fields, src) -> dict:
    cid = chunk["chunk_id"]
    quote = chunk.get("text", "")[:400]
    name = fields.get("RPRSNT_RAWMTRL_NM") or fields.get("RAWMTRL_NM") or "(원료)"
    ing_id = f"ingredient:{chunk['document_id']}:{cid}"
    ent = [C.entity(
        ing_id, "Ingredient", name, normalized_value=name,
        attributes={k: fields[k] for k in ("ENG_NM", "SCNM", "USE_CND_NM", "REGN_CD_NM", "MLSFC_NM") if fields.get(k)},
        evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")],
    )]
    return C.result(chunk, f"ex-raw-{cid}", ent, [],
                    notes=["단일 원료 레코드. 이 청크에서 Product 관계는 찾지 않음(none_found)."])


def _functional_ingredient(chunk, fields, src) -> dict:
    cid = chunk["chunk_id"]
    quote = chunk.get("text", "")[:400]
    recog = str(fields.get("HF_FNCLTY_MTRAL_RCOGN_NO") or "")
    name = fields.get("RAWMTRL_NM") or "(기능성원료)"
    ing_id = f"ingredient:funcrecog:{C.slug(recog) or cid}"
    fc_id = f"funcclaim:{C.slug(recog) or cid}"
    ent = [
        C.entity(ing_id, "Ingredient", name, normalized_value=name, official_id=recog or None,
                 attributes={k: fields[k] for k in ("APLC_RAWMTRL_NM", "DAY_INTK_LOWLIMIT", "DAY_INTK_HIGHLIMIT") if fields.get(k)},
                 evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")]),
        C.entity(fc_id, "FunctionalClaim", (fields.get("PRIMARY_FNCLTY") or "").strip()[:120] or "(기능성)",
                 normalized_value=(fields.get("PRIMARY_FNCLTY") or "").strip()[:120] or None, official_id=recog or None,
                 attributes={"recognition_no": recog} if recog else {},
                 evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")]),
    ]
    rels = [C.relationship(
        f"rel:has-claim:{ing_id}:{fc_id}", ing_id, "HAS_CLAIM", fc_id,
        relationship_status="source_confirmed", evidence_type="structured_field",
        extraction_method="structured_field_mapping",
        evidence_list=[C.evidence(src, quote, "structured_field", "relationship")],
    )]
    return C.result(chunk, f"ex-funcing-{cid}", ent, rels)


def extract(chunk: dict) -> dict | None:
    fields = C.record_fields(chunk)
    kind = detect_kind(chunk, fields)
    if kind is None:
        return None
    src = C.source_ref(chunk)
    dispatch = {
        "enforcement": _enforcement, "product": _product,
        "raw_material": _raw_material, "functional_ingredient": _functional_ingredient,
    }
    return dispatch[kind](chunk, fields, src)
