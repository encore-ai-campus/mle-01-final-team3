"""Source-grounded classification. Missing mok is an item-level candidate (R2).

An item candidate uses 법8-1-N, never an invented annex mok. No semantic
classification from isolated claim keywords; keep the source basis and review state.
"""
import re

from . import common as C, legal_parser as L, normalization as N

_ANNEX = re.compile(r"\[\s*별표\s*1\s*\]\s*([1-8])\s*\.[^.\d]{0,100}?([가나다라마바사아자차카타파하])\s*\.")
_HEADINGS = {
    1: r"질병의\s*예방\s*[ㆍ·・및/]+\s*치료에\s*효능",
    2: r"의약품으로\s*인식",
    3: r"건강기능식품으로\s*인식",
    4: r"거짓\s*[ㆍ·・및/]+\s*과장",
    5: r"소비자를\s*기만",
    6: r"다른\s*업체.*비방",
    7: r"객관적인\s*근거.*비교",
    8: r"사행심.*음란",
}


def item_classification(item, quote):
    entries = [e for e in L._violation_mapping()["violation_codes"]
               if e["law_item"] == item and e.get("status", "active") == "active"]
    if not entries:
        return None
    exact = L.violation_code_for_law_item(item)
    return {"code": exact["violation_code"] if exact else f"법8-1-{item}",
            "scope": "annex_code" if exact else "law_item", "quote": quote}


def classifications(text, *, context_law=None, headings=False):
    out = []
    if headings:
        valid = {e["violation_code"] for e in L._violation_mapping()["violation_codes"]
                 if e.get("status", "active") == "active"}
        # Annex labels count only in food labeling law context.
        if "식품표시광고법" in text or "식품 등의 표시" in text:
            for m in _ANNEX.finditer(text):
                code = f"{m[1]}-{m[2]}"
                if code in valid:
                    out.append({"code": code, "scope": "annex_code", "quote": m[0]})
    for cit in L.parse_citations(text):
        law = N.resolve_law_name(cit.get("law_name")) or context_law
        if law == N.FOOD_LABEL_LAW and (cit.get("article"), cit.get("paragraph")) == (8, 1):
            candidate = item_classification(cit.get("item"), cit.get("raw") or text[:500])
            if candidate:
                out.append(candidate)
    if headings:
        for item, pattern in _HEADINGS.items():
            m = re.search(rf"(?m)^\s*{item}\s*[.)]?\s*{pattern}[^\n]*", text)
            if m:
                out.append(item_classification(item, m[0].strip()))
    # More specific evidence wins within one item; unrelated items stay separate.
    specific = {int(c["code"].split("-")[0]) for c in out if re.match(r"^[1-8]-", c["code"])}
    unique = {}
    for c in out:
        if c is None or (c["scope"] == "law_item" and int(c["code"].rsplit("-", 1)[1]) in specific):
            continue
        unique.setdefault(c["code"], c)
    return list(unique.values())


def attach(entities, relationships, owner_id, claim_ids, src, candidates, *, confirmed=False):
    for c in candidates:
        vt, prov, defined = L.violation_with_provision(c["code"], src, c["quote"])
        vt["attributes"].update(classification_scope=c["scope"], rule_version=L.violation_rule_version())
        if c["scope"] == "law_item":
            vt["attributes"]["code_system"] = "법 제8조제1항 호 단위 후보"
        for e in (vt, prov):
            if e is not None and e["entity_id"] not in {x["entity_id"] for x in entities}:
                entities.append(e)
        if defined is not None and defined["relationship_id"] not in {r["relationship_id"] for r in relationships}:
            relationships.append(defined)
        certain = confirmed and c["scope"] == "annex_code"
        for subject, predicate in [(owner_id, "CLASSIFIED_AS"), *[(cid, "INDICATES_RISK_OF") for cid in claim_ids]]:
            relationships.append(C.relationship(
                f"rel:{predicate.lower()}:{subject}:{vt['entity_id']}", subject, predicate, vt["entity_id"],
                relationship_status="source_confirmed" if certain else "system_candidate",
                review_status="not_reviewed" if certain else "pending", evidence_type="direct_text",
                extraction_method="rule_mapping",
                evidence_list=[C.evidence(src, c["quote"], "direct_text", "relationship" if certain else "candidate_generation")]))
