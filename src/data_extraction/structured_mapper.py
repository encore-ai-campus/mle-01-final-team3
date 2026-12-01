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
  기능성원료 Ingredient=인정번호.
  FunctionalClaim 은 인정번호 단독키 금지(스키마 v1.1) → 출처 범위 키. 없으면 출처 범위 키 + merge_candidate_key(사람 검토용).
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


def _split_ingredients(raw: str, max_len: int = 40) -> list[str]:
    """원재료 문자열을 쉼표·세미콜론·슬래시로 나눈다. 괄호 안 구분자(배합비 '대추60%,구기자12%')는 나누지 않는다.
    같은 이름이 반복되면 한 번만 둔다."""
    parts, buf, depth = [], [], 0
    for ch in raw or "":
        if ch in "([":
            depth += 1
        elif ch in ")]" and depth:
            depth -= 1
        if ch in ",;/" and depth == 0:
            parts.append("".join(buf)); buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    out = []
    for p in parts:
        p = p.strip()
        if p.startswith("(") and p.endswith(")"):
            p = p[1:-1].strip()
        if p and len(p) <= max_len and p not in out:
            out.append(p)
    return out


# 건강기능식품 품목제조신고(I0030) 원재료 필드. RAWMTRL_NM 은 이 데이터셋에서 '기능성 원료 분류'(예: 홍삼제품,
# 프로바이오틱스 제품)라 원재료가 아니다 → 제품 속성(functional_raw_material_category)으로만 둔다.
HF_INGREDIENT_FIELDS = (("INDIV_RAWMTRL_NM", "functional"), ("ETC_RAWMTRL_NM", "other"), ("CAP_RAWMTRL_NM", "capsule"))


def product_ingredient_fields(fields: dict) -> list[tuple[str, str]]:
    """(필드명, 원재료 역할) 목록. I0030 이면 개별·기타·캡슐 원재료, 아니면 RAWMTRL_NM 하나."""
    if "INDIV_RAWMTRL_NM" in fields:
        return [(k, role) for k, role in HF_INGREDIENT_FIELDS if fields.get(k)]
    return [("RAWMTRL_NM", "unspecified")] if fields.get("RAWMTRL_NM") else []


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


def _ingredient_entity(name, src, idx, report, quote_field, role: str = "unspecified", source_field: str = "RAWMTRL_NM"):
    norm = N.clean_text(name)
    scope_key = N.source_scope_key(src["document_id"], src["chunk_id"], f"ingredient:{idx:02d}")
    ing_id, scope = N.canonical_id("Ingredient", source_scope_key=scope_key)
    attrs = {"identity_scope": scope, "identity_basis": "product_record_mention",
             "merge_candidate_key": N.merge_candidate_key("Ingredient", norm),
             "ingredient_role": role, "source_field": source_field}
    return C.entity(ing_id, "Ingredient", name, normalized_value=norm, attributes=attrs,
                    evidence_list=[C.evidence(src, quote_field, "structured_field", "entity_mention")]), ing_id


# 식품 표시·광고 심의와 직접 관련된 법령(인용이 이 법령으로 해석되면 광고·표시 관련 처분)
AD_LAWS = (
    "식품 등의 표시·광고에 관한 법률",
    "식품등의 부당한 표시 또는 광고의 내용 기준",
    "부당한 표시 또는 광고로 보지 아니하는 식품등의 기능성 표시 또는 광고에 관한 규정",
    "건강기능식품의 표시기준",
    "표시·광고의 공정화에 관한 법률",
)
# 위반 내용(VILTCN)의 광고·표시 신호어. '표시'는 표시기준 위반(식품표시광고법 소관)도 포함한다.
AD_KEYWORDS = ("광고", "허위", "과대", "기능성", "질병", "표시")
FOOD_CONTEXT_RE = re.compile(r"식품|식재료|건강기능|영양제|음료")
FOOD_AD_TARGET_RE = re.compile(r"식품|제품|영양제|음료")


def ad_relevance(fields: dict, cited: list[dict]) -> dict:
    """처분이 식품 표시·광고 심의와 관련 있는지(규칙 판정). 근거를 함께 남긴다.

    ad_related        : bool
    ad_related_basis  : law:<법령명> (인용이 표시·광고 법령으로 해석됨) | keyword:<신호어> (위반 내용) | none
    법령 근거를 키워드보다 우선한다. 키워드는 식품 문맥이 있을 때만 사용하며,
    '광고' 단독으로는 관련성을 인정하지 않는다. 이 판정은 표현 존재의 근거가 아니다.
    """
    laws = [res.get("law_name") or "" for res in cited]
    laws.append(N.resolve_law_name(str(fields.get("LAWORD_CD_NM") or "").strip()) or "")
    text = str(fields.get("VILTCN") or "")
    food_context = bool(FOOD_CONTEXT_RE.search(text) or any(FOOD_CONTEXT_RE.search(law) for law in laws))
    for law in laws:
        if law == "표시·광고의 공정화에 관한 법률" and not food_context:
            continue
        if any(law == ad or law.startswith(ad + " ") for ad in AD_LAWS):
            return {"ad_related": True, "ad_related_basis": f"law:{law}"}
    if not food_context:
        return {"ad_related": False, "ad_related_basis": "none"}
    for kw in AD_KEYWORDS:
        if kw == "광고" and not FOOD_AD_TARGET_RE.search(text):
            continue
        if kw in text:
            return {"ad_related": True, "ad_related_basis": f"keyword:{kw}"}
    return {"ad_related": False, "ad_related_basis": "none"}


# 처분 위반 내용의 인용 부호(’…’ 처럼 여닫는 기호가 같은 경우가 많다)
_QUOTE_CHARS = "’‘'“”\""
_QUOTED_RE = re.compile(r"[’‘'“”\"]\s*([^’‘'“”\"]{1,80}?)\s*[’‘'“”\"]")


def viltcn_claims(text: str) -> list[str]:
    """처분 위반 내용에서 인용 부호로 묶인 광고 표현을 뽑는다(규칙).

    - 인용 뒤가 '등'(등을/등의/등으로)이면 광고 표현 → 쉼표로 나눠 각각 하나의 표현
    - '등 11개 제품'·'등의 제품'처럼 제품을 나열하는 인용은 제품명이라 제외
    """
    claims: list[str] = []
    for m in _QUOTED_RE.finditer(text or ""):
        tail = text[m.end():m.end() + 60].lstrip()
        if not tail.startswith("등"):
            continue
        if re.match(r"등(?:의)?\s*(?:(?:총\s*)?\d+\s*개\s*)?(?:제품|품목|상품)", tail):
            continue
        for part in m.group(1).split(","):
            part = part.strip()
            if part and part not in claims:
                claims.append(part)
    return claims


def _enforcement_claims(ea_id, cited, fields, src, ent, rels) -> None:
    """광고 관련 처분: 위반 표현(AdvertisementClaim)과 위반 유형(ViolationType)까지 연결한다.

    목이 특정되지 않는 인용은 법8-1-N 호 단위 후보로 연결한다. 광고 표현은
    원문 인용에서만 추출하고, 기관의 서술형 위반 내용은 처분의 VILTCN 속성에만 둔다.
    """
    text = str(fields.get("VILTCN") or "")
    from . import claim_classification as CC
    claims = viltcn_claims(text)
    if not claims:
        return
    claim_ids = []
    for idx, expr in enumerate(claims, start=1):
        cl_id, _ = N.canonical_id("AdvertisementClaim", source_scope_key=N.source_scope_key(
            src["document_id"], src["chunk_id"], f"advertisement-claim:{idx:02d}"))
        ent.append(C.entity(cl_id, "AdvertisementClaim", expr, normalized_value=N.clean_text(expr),
                            attributes={"identity_scope": "source_local", "claim_source": "enforcement_viltcn"},
                            evidence_list=[C.evidence(src, expr, "direct_text", "entity_mention")]))
        rels.append(C.relationship(
            f"rel:contains-expression:{ea_id}:{cl_id}", ea_id, "CONTAINS_EXPRESSION", cl_id,
            relationship_status="source_confirmed", evidence_type="direct_text",
            extraction_method="rule_mapping",
            evidence_list=[C.evidence(src, expr, "direct_text", "relationship")]))
        claim_ids.append(cl_id)
    candidates = CC.classifications(text, context_law=N.resolve_law_name(fields.get("LAWORD_CD_NM")))
    for res in cited:
        if res["resolution"] != "resolved" or res.get("law_name") != N.FOOD_LABEL_LAW:
            continue
        cit = res["citation"]
        if (cit.get("article"), cit.get("paragraph")) != (8, 1):
            continue
        candidate = CC.item_classification(cit.get("item"), fields.get("LAWORD_CD_NM") or text)
        if candidate:
            candidates.append(candidate)
    CC.attach(ent, rels, ea_id, claim_ids, src,
              list({c["code"]: c for c in candidates}.values()), confirmed=True)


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
    # 지시어('법'·'같은 법')가 앞 인용의 법령명을 이어받도록 텍스트 순서대로 한꺼번에 해석한다
    # 위반 법령 필드(LAWORD_CD_NM)가 조 없이 법령명만 줄 때도 있다 → 위반 내용의 '법 제N조'가 이어받을 법령
    record_law = N.resolve_law_name(str(fields.get("LAWORD_CD_NM") or "").strip())
    # 두 필드를 따로 파싱해 항·호 탐색 구간이 필드 경계를 넘지 않게 한다(순서는 위반 법령 → 위반 내용)
    parsed = [c for k in ("LAWORD_CD_NM", "VILTCN") for c in L.parse_citations(str(fields.get(k) or ""))]
    cited = L.resolve_citations(L.dedupe_citations(parsed)[:3], context_law=record_law)
    # 법령명을 이어받은 뒤 같은 조항이 된 인용(위반 법령 필드와 위반 내용이 같은 조를 가리킴)은 한 번만
    seen_keys: set = set()
    cited = [r for r in cited if not (r.get("citation_key") and (r["citation_key"] in seen_keys
                                                                   or seen_keys.add(r["citation_key"])))]
    for res in cited:
        prov = L.provision_entity_for(res, src, law_text[:300])
        if prov is None:
            continue  # 원문 코퍼스에 없는 조항·판독 불가 법령명 → 노드 없이 인용만 보존
        if prov["entity_id"] in {e["entity_id"] for e in ent}:
            continue  # 다른 표기의 인용이 같은 원문 조항으로 풀린 경우(엔티티·관계 중복 방지)
        ent.append(prov)
        rels.append(C.relationship(
            f"rel:grounded-in:{ea_id}:{prov['entity_id']}", ea_id, "GROUNDED_IN", prov["entity_id"],
            relationship_status="source_confirmed", evidence_type="structured_field",
            extraction_method="rule_mapping",
            evidence_list=[C.evidence(src, law_text[:300], "structured_field", "relationship")],
        ))
    # EnforcementAction: 근거 인용 전체와 해석 상태(원문 없는 인용도 여기 남는다)
    ent[0]["attributes"].update(L.citation_attributes(cited, "cited_provision"))
    ent[0]["attributes"].update(ad_relevance(fields, cited))
    if ent[0]["attributes"]["ad_related"]:
        _enforcement_claims(ea_id, cited, fields, src, ent, rels)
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
        attributes={"identity_scope": prod_scope, **{k: fields[k] for k in ("PRDLST_DCNM", "PRDLST_CDNM", "PRIMARY_FNCLTY", "PRDT_SHAP_CD_NM") if fields.get(k)},
                    **({"functional_raw_material_category": fields["RAWMTRL_NM"]}
                       if "INDIV_RAWMTRL_NM" in fields and fields.get("RAWMTRL_NM") else {})},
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
    idx = 0
    max_len = 80 if "INDIV_RAWMTRL_NM" in fields else 40  # I0030 개별원재료는 균주·함량 표기가 길다
    for field, role in product_ingredient_fields(fields):
        raw = fields.get(field) or ""
        quote_field = f'"{field}": "{raw[:200]}"'
        for name in _split_ingredients(raw, max_len=max_len):
            idx += 1
            ing_ent, ing_id = _ingredient_entity(name, src, idx, report, quote_field, role, field)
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


_KOREAN_PART_RE = re.compile(r"\(국문\)\s*(.*?)\s*(?:\(영문\)|$)", re.S)


def functional_claim_text(fields: dict) -> str | None:
    """기능성 문구. 개별인정(PRIMARY_FNCLTY)은 '(국문) … (영문) …' 형식이라 국문만, 인정현황은 FNCLTY_CN."""
    raw = str(fields.get("PRIMARY_FNCLTY") or fields.get("FNCLTY_CN") or "").strip()
    if not raw:
        return None
    m = _KOREAN_PART_RE.search(raw)
    text = m.group(1) if m and m.group(1).strip() else raw
    return N.clean_text(text.strip().strip("“”\"")) or None


def _functional_ingredient(chunk, fields, src) -> dict:
    cid = chunk["chunk_id"]
    quote = chunk.get("text", "")[:400]
    recog_raw = str(fields.get("HF_FNCLTY_MTRAL_RCOGN_NO") or "").strip()
    recog = N.normalize_recognition_no(recog_raw) or ""
    # 개별인정 자료는 RAWMTRL_NM·PRIMARY_FNCLTY, 기능성원료 인정현황 자료는 APLC_RAWMTRL_NM·FNCLTY_CN
    name = fields.get("RAWMTRL_NM") or fields.get("APLC_RAWMTRL_NM") or "(기능성원료)"
    fnclty = functional_claim_text(fields)
    if recog:
        ing_id, ing_scope = N.global_id("Ingredient", f"인정:{recog}")
    else:
        ing_id, ing_scope = N.canonical_id("Ingredient", source_scope_key=N.source_scope_key(src["document_id"], cid, "ingredient"))
    # 스키마 설계서 v1.1: FunctionalClaim 은 '인정번호 단독키 금지'. 같은 인정번호라도 문서마다 기능성 문구가
    # 다를 수 있어 출처 범위 키로 두고 recognition_no 는 속성으로만 보존한다.
    fc_id, fc_scope = N.canonical_id("FunctionalClaim", source_scope_key=N.source_scope_key(src["document_id"], cid, "functional-claim"))
    ing_attrs = {"identity_scope": ing_scope,
                 **{k: fields[k] for k in ("APLC_RAWMTRL_NM", "DAY_INTK_LOWLIMIT", "DAY_INTK_HIGHLIMIT") if fields.get(k)}}
    if ing_scope == "source_local":
        ing_attrs["merge_candidate_key"] = N.merge_candidate_key("Ingredient", N.clean_text(name))
    ent = [
        C.entity(ing_id, "Ingredient", name, normalized_value=N.clean_text(name), official_id=recog or None,
                 attributes=ing_attrs,
                 evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")]),
    ]
    rels = []
    # 기능성 내용 필드가 비어 있으면 FunctionalClaim 을 만들지 않는다(자리표시 '(기능성)' 노드는 근거 없는 개체).
    if fnclty:
        ent.append(C.entity(fc_id, "FunctionalClaim", fnclty[:120],
                 normalized_value=fnclty, official_id=recog or None,
                 attributes={"identity_scope": fc_scope,
                             **({"recognition_no": recog, "recognition_no_raw": recog_raw} if recog else {}),
                             **({"fnclty_raw": str(fields.get("PRIMARY_FNCLTY") or fields.get("FNCLTY_CN"))[:1000]}
                                if (fields.get("PRIMARY_FNCLTY") or fields.get("FNCLTY_CN")) else {})},
                 evidence_list=[C.evidence(src, quote, "structured_field", "entity_mention")]))
        rels.append(C.relationship(
            f"rel:has-claim:{ing_id}:{fc_id}", ing_id, "HAS_CLAIM", fc_id,
            relationship_status="source_confirmed", evidence_type="structured_field",
            extraction_method="structured_field_mapping",
            evidence_list=[C.evidence(src, quote, "structured_field", "relationship")],
        ))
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
