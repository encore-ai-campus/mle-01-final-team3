"""구조화 레코드 → 개체·관계 결정론 매핑(LLM 미사용).

처리 종류:
- enforcement       : 식품안전나라 위반/처분 레코드 → EnforcementAction + Company + LegalProvision
- product           : 건기식/일반식품 제품 레코드 → Product + Company + Ingredient
- raw_material      : 식품원료 레코드 → Ingredient (관계 없음)
- functional_ingredient : 개별인정 기능성원료 → Ingredient + FunctionalClaim

설계 규칙 반영:
- 같은 레코드 내 필드 연결은 source_confirmed (extraction_examples 시나리오 1·3).
- BSSH_NM 만으로 제조 역할을 확정하지 않는다 → MANUFACTURES 는 system_candidate/pending.
- ID(normalization.py 기준): 공식 ID가 있으면 전역 키 — Company=LCNS_NO, Product=PRDLST_REPORT_NO,
  기능성원료 Ingredient/FunctionalClaim=인정번호. 없으면 출처 범위 키 + merge_candidate_key(사람 검토용).
"""
from __future__ import annotations

import re

from . import common as C
from . import legal_parser as L
from . import normalization as N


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


def _company_entity(fields, src, quote, doc_id, cid):
    """Company 엔티티(정규화 적용). 없으면 None."""
    name = fields.get("BSSH_NM") or fields.get("PRCSCITYPOINT_BSSHNM")
    if not name:
        return None
    lcns = str(fields.get("LCNS_NO") or "").strip() or None
    norm = N.clean_text(name)
    if lcns:
        comp_id, scope = N.global_id("Company", lcns)
    else:
        comp_id, scope = N.canonical_id("Company", source_scope_key=N.source_scope_key(doc_id, cid, "company"))
    attrs = {k: fields[k] for k in ("INDUTY_CD_NM", "ADDR") if fields.get(k)}
    attrs["identity_scope"] = scope
    if scope == "source_local":
        attrs["merge_candidate_key"] = N.merge_candidate_key("Company", norm)
    return C.entity(comp_id, "Company", name, normalized_value=norm, official_id=lcns,
                    attributes=attrs,
                    evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")]), comp_id


def _ingredient_entity(name, src, idx, report, quote_field):
    norm = N.clean_text(name)
    scope_key = N.source_scope_key(src["document_id"], src["chunk_id"], f"ingredient:{idx:02d}")
    ing_id, scope = N.canonical_id("Ingredient", source_scope_key=scope_key)
    attrs = {"identity_scope": scope, "identity_basis": "product_record_mention",
             "merge_candidate_key": N.merge_candidate_key("Ingredient", norm)}
    return C.entity(ing_id, "Ingredient", name, normalized_value=norm, attributes=attrs,
                    evidence_list=[C.evidence(src, quote_field, "structured_field", "entity_mention")]), ing_id


def _enforcement(chunk, fields, src) -> dict:
    cid = chunk["chunk_id"]
    seq = str(fields.get("DSPSDTLS_SEQ") or cid)
    quote = chunk.get("text", "")[:400]
    ent, rels = [], []
    ea_scope = N.source_scope_key(src["document_id"], cid, "enforcement-action")
    ea_id, _ = N.canonical_id("EnforcementAction", source_scope_key=ea_scope)
    ent.append(C.entity(
        ea_id, "EnforcementAction", N.clean_text(fields.get("DSPSCN") or fields.get("DSPS_TYPECD_NM") or "처분"),
        normalized_value=N.clean_text(fields.get("DSPS_TYPECD_NM")), official_id=seq,
        attributes={k: fields[k] for k in ("DSPS_TYPECD_NM", "DSPS_DCSNDT", "VILTCN", "DSPS_INSTTCD_NM", "INDUTY_CD_NM") if fields.get(k)},
        evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")],
    ))
    comp = _company_entity(fields, src, quote, chunk["document_id"], cid)
    if comp:
        comp_ent, comp_id = comp
        ent.append(comp_ent)
        rels.append(C.relationship(
            f"rel:issued-for:{ea_id}:{comp_id}", ea_id, "ISSUED_FOR", comp_id,
            relationship_status="source_confirmed", evidence_type="structured_field",
            extraction_method="structured_field_mapping",
            evidence_list=[C.evidence(src, quote, "structured_field", "relationship")],
        ))
    law_text = " ".join(str(fields.get(k, "")) for k in ("LAWORD_CD_NM", "VILTCN"))
    for cit in L.dedupe_citations(L.parse_citations(law_text))[:3]:
        prov = L.provision_entity(cit, src, law_text[:300], from_citation=True)
        if prov["entity_id"] in {e["entity_id"] for e in ent}:
            continue  # 다른 표기의 인용이 같은 전역 조항으로 풀린 경우(엔티티·관계 중복 방지)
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
    official_report = str(fields.get("PRDLST_REPORT_NO") or "").strip() or None
    report = official_report or str(chunk.get("original_id") or cid)
    confirmed = chunk.get("link_status") == "confirmed_from_same_record_product_raw_material_fields"
    if official_report:
        prod_id, prod_scope = N.global_id("Product", official_report)
    else:
        prod_id, prod_scope = N.canonical_id("Product", source_scope_key=N.source_scope_key(src["document_id"], cid, "product"))
    ent = [C.entity(
        prod_id, "Product", fields.get("PRDLST_NM") or "(제품)",
        normalized_value=N.clean_text(fields.get("PRDLST_NM")), official_id=report,
        attributes={"identity_scope": prod_scope, **{k: fields[k] for k in ("PRDLST_DCNM", "PRDLST_CDNM", "PRIMARY_FNCLTY", "PRDT_SHAP_CD_NM") if fields.get(k)}},
        evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")],
    )]
    rels = []
    comp = _company_entity(fields, src, quote, chunk["document_id"], cid)
    if comp:
        comp_ent, comp_id = comp
        ent.append(comp_ent)
        # 설계: BSSH_NM 만으로 역할 확정 금지 → system_candidate/pending
        rels.append(C.relationship(
            f"rel:manufactures:{comp_id}:{prod_id}", comp_id, "MANUFACTURES", prod_id,
            relationship_status="system_candidate", evidence_type="structured_field",
            extraction_method="structured_field_mapping", review_status="pending", confidence=0.6,
            evidence_list=[C.evidence(src, quote, "structured_field", "relationship")],
        ))
    raw = fields.get("RAWMTRL_NM") or ""
    quote_field = f'"RAWMTRL_NM": "{raw[:200]}"'
    for idx, name in enumerate(_split_ingredients(raw), start=1):
        ing_ent, ing_id = _ingredient_entity(name, src, idx, report, quote_field)
        ent.append(ing_ent)
        rels.append(C.relationship(
            f"rel:contains:{prod_id}:{ing_id}", prod_id, "CONTAINS", ing_id,
            relationship_status="source_confirmed" if confirmed else "system_candidate",
            evidence_type="structured_field", extraction_method="structured_field_mapping",
            review_status="not_reviewed" if confirmed else "pending",
            evidence_list=[C.evidence(src, quote_field, "structured_field", "relationship")],
        ))
    return C.result(chunk, f"ex-product-{cid}", ent, rels)


def _raw_material(chunk, fields, src) -> dict:
    cid = chunk["chunk_id"]
    quote = chunk.get("text", "")[:400]
    name = fields.get("RPRSNT_RAWMTRL_NM") or fields.get("RAWMTRL_NM") or "(원료)"
    norm = N.clean_text(name)
    ing_scope = N.source_scope_key(src["document_id"], cid, "ingredient:01")
    ing_id, scope = N.canonical_id("Ingredient", source_scope_key=ing_scope)
    attrs = {"identity_scope": scope, "merge_candidate_key": N.merge_candidate_key("Ingredient", norm),
             **{k: fields[k] for k in ("ENG_NM", "SCNM", "USE_CND_NM", "REGN_CD_NM", "MLSFC_NM") if fields.get(k)}}
    ent = [C.entity(ing_id, "Ingredient", name, normalized_value=norm, attributes=attrs,
                    evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")])]
    return C.result(chunk, f"ex-raw-{cid}", ent, [],
                    notes=["단일 원료 레코드. 이 청크에서 Product 관계는 찾지 않음(none_found)."])


def _functional_ingredient(chunk, fields, src) -> dict:
    cid = chunk["chunk_id"]
    quote = chunk.get("text", "")[:400]
    recog_raw = str(fields.get("HF_FNCLTY_MTRAL_RCOGN_NO") or "").strip()
    recog = N.normalize_recognition_no(recog_raw) or ""
    name = fields.get("RAWMTRL_NM") or "(기능성원료)"
    fnclty = N.clean_text(fields.get("PRIMARY_FNCLTY"))
    if recog:
        ing_id, ing_scope = N.global_id("Ingredient", f"인정:{recog}")
        fc_id, fc_scope = N.global_id("FunctionalClaim", f"인정:{recog}")
    else:
        ing_id, ing_scope = N.canonical_id("Ingredient", source_scope_key=N.source_scope_key(src["document_id"], cid, "ingredient"))
        fc_id, fc_scope = N.canonical_id("FunctionalClaim", source_scope_key=N.source_scope_key(src["document_id"], cid, "functional-claim"))
    ing_attrs = {"identity_scope": ing_scope,
                 **{k: fields[k] for k in ("APLC_RAWMTRL_NM", "DAY_INTK_LOWLIMIT", "DAY_INTK_HIGHLIMIT") if fields.get(k)}}
    if ing_scope == "source_local":
        ing_attrs["merge_candidate_key"] = N.merge_candidate_key("Ingredient", N.clean_text(name))
    ent = [
        C.entity(ing_id, "Ingredient", name, normalized_value=N.clean_text(name), official_id=recog or None,
                 attributes=ing_attrs,
                 evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")]),
        C.entity(fc_id, "FunctionalClaim", (fnclty or "(기능성)")[:120],
                 normalized_value=(fnclty or None), official_id=recog or None,
                 attributes={"identity_scope": fc_scope,
                             **({"recognition_no": recog, "recognition_no_raw": recog_raw} if recog else {})},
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
