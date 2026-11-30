"""법조항 추출(결정론 규칙).

두 가지 용도:
1. law 문서 청크(article/item/paragraph/subitem) → LegalProvision + LegalDocument + PART_OF
2. 임의 텍스트의 법조항 인용 파싱(예: 식품안전나라 LAWORD_CD_NM, 사례집 캡션) →
   LegalProvision + GROUNDED_IN/DEFINED_BY 근거

인용 예: "제8조제1항제5호", "축산물 위생관리법 제27조(허가의 취소 등) 3항1호"
"""
from __future__ import annotations

import re

from . import common as C
from . import normalization as N

# 법령명: 「...」 또는 조문 앞의 '...법/시행령/시행규칙/고시' 명칭
LAW_NAME_RE = re.compile(r"(?:「([^」]+)」|([가-힣·\s]+?(?:법|법률|시행령|시행규칙|고시|규정|기준)))(?=\s*제?\s*\d+\s*조)")
ARTICLE_RE = re.compile(r"제\s*(\d+)\s*조(?:의\s*(\d+))?")
PARA_RE = re.compile(r"(?:제\s*)?(\d+)\s*항")
ITEM_RE = re.compile(r"(?:제\s*)?(\d+)\s*호")
SUBITEM_RE = re.compile(r"([가-힣])\s*목")


def parse_citations(text: str) -> list[dict]:
    """텍스트에서 법조항 인용을 찾는다. 조 단위로 끊어 각 인용의 법령명·조·항·호를 반환."""
    citations = []
    for m in ARTICLE_RE.finditer(text):
        start, end = m.span()
        window = text[end:end + 25]  # 조 뒤 짧은 구간에서 항/호를 찾는다
        # 법령명: 조 앞쪽에서 가장 가까운 매치(전체 텍스트에서 end<=start 중 마지막)
        law = None
        for lm in LAW_NAME_RE.finditer(text):
            if lm.end() <= start:
                law = (lm.group(1) or lm.group(2) or "").strip()
            else:
                break
        article = int(m.group(1))
        sub_article = int(m.group(2)) if m.group(2) else None
        para = PARA_RE.search(window)
        item = ITEM_RE.search(window)
        sub = SUBITEM_RE.search(window)
        citations.append({
            "law_name": law,
            "article": article,
            "article_sub": sub_article,
            "paragraph": int(para.group(1)) if para else None,
            "item": int(item.group(1)) if item else None,
            "subitem": sub.group(1) if sub else None,
        })
    return citations


def dedupe_citations(cits: list[dict]) -> list[dict]:
    """같은 (법령명, 조, 항)의 인용 중 가장 구체적인 것(호·목이 더 채워진 것)만 남긴다."""
    best: dict[tuple, dict] = {}

    def spec(c):
        return sum(c.get(k) is not None for k in ("item", "subitem"))

    for c in cits:
        key = (c.get("law_name"), c["article"], c.get("article_sub"), c.get("paragraph"))
        if key not in best or spec(c) > spec(best[key]):
            best[key] = c
    return list(best.values())


def provision_id(cit: dict) -> str:
    law = C.slug(cit.get("law_name") or "law", 24)
    parts = [f"A{cit['article']}"]
    if cit.get("article_sub"):
        parts.append(f"-{cit['article_sub']}")
    if cit.get("paragraph"):
        parts.append(f"P{cit['paragraph']}")
    if cit.get("item"):
        parts.append(f"I{cit['item']}")
    if cit.get("subitem"):
        parts.append(f"M{cit['subitem']}")
    return "provision:" + law + ":" + "".join(parts)


def _provision_label(cit: dict) -> str:
    s = f"제{cit['article']}조"
    if cit.get("article_sub"):
        s += f"의{cit['article_sub']}"
    if cit.get("paragraph"):
        s += f" 제{cit['paragraph']}항"
    if cit.get("item"):
        s += f" 제{cit['item']}호"
    if cit.get("subitem"):
        s += f" {cit['subitem']}목"
    return s


def provision_entity(cit: dict, src: dict, quote: str, *, from_citation: bool) -> dict:
    """인용/청크에서 LegalProvision 엔티티를 만든다."""
    etype = "direct_text" if not from_citation else "curated_mapping"
    attrs = {k: cit[k] for k in ("article", "paragraph", "item", "subitem") if cit.get(k) is not None}
    if cit.get("law_name"):
        attrs["law_name"] = cit["law_name"]
    label = _provision_label(cit)
    normalized = (f"{cit['law_name']} {label}" if cit.get("law_name") else label)
    return C.entity(
        provision_id(cit), "LegalProvision", label,
        normalized_value=normalized, attributes=attrs,
        extraction_status="source_confirmed",
        evidence_list=[C.evidence(src, quote, etype, "entity_mention")],
    )


def from_law_chunk(chunk: dict) -> dict | None:
    """law 문서의 조문 청크 → LegalProvision + LegalDocument + PART_OF."""
    if chunk.get("article") is None:
        return None
    src = C.source_ref(chunk)
    text = chunk.get("text", "")
    cit = {
        "law_name": None, "article": chunk["article"], "article_sub": None,
        "paragraph": chunk.get("paragraph"), "item": chunk.get("item"),
        "subitem": chunk.get("subitem"),
    }
    prov = provision_entity(cit, src, text, from_citation=False)
    prov["attributes"]["full_text"] = text[:300]
    doc_id = f"legaldoc:{chunk['document_id']}"
    doc = C.entity(
        doc_id, "LegalDocument", chunk.get("source_path", chunk["document_id"]).split("/")[-1],
        official_id=chunk["document_id"],
        evidence_list=[C.evidence(src, text, "structured_field", "entity_mention")],
    )
    rel = C.relationship(
        f"rel:part-of:{prov['entity_id']}:{doc_id}", prov["entity_id"], "PART_OF", doc_id,
        relationship_status="source_confirmed", evidence_type="structured_field",
        extraction_method="structured_field_mapping",
        evidence_list=[C.evidence(src, text, "structured_field", "relationship")],
    )
    return C.result(chunk, f"ex-law-{chunk['chunk_id']}", [prov, doc], [rel])


def violation_entity(code: str, src: dict, quote: str, *, status: str = "active",
                     deprecated_on: str | None = None) -> dict:
    """시행령 별표1 코드로 ViolationType 엔티티. 키=코드(official), 폐기는 삭제 대신 상태 속성."""
    vt_id, _ = N.canonical_id("ViolationType", official_id=code)
    attrs = {"source_code": code, "code_system": N.VIOLATION_CODE_SYSTEM, "status": status}
    if deprecated_on:
        attrs["deprecated_on"] = deprecated_on
    return C.entity(vt_id, "ViolationType", code, normalized_value=code, official_id=code,
                    attributes=attrs,
                    evidence_list=[C.evidence(src, quote, "curated_mapping", "entity_mention")])


def violation_with_provision(code: str, src: dict, quote: str, *, status: str = "active",
                             deprecated_on: str | None = None):
    """별표1 코드 → (ViolationType, LegalProvision|None, DEFINED_BY rel|None).

    R2 확인①(코드 앞 숫자=법 제8조1항 호)에 따라 DEFINED_BY 를 만든다.
    """
    vt = violation_entity(code, src, quote, status=status, deprecated_on=deprecated_on)
    cit = N.violation_code_to_citation(code)
    if not cit:
        return vt, None, None
    prov = provision_entity(cit, src, quote, from_citation=True)
    rel = C.relationship(
        f"rel:defined-by:{vt['entity_id']}:{prov['entity_id']}", vt["entity_id"], "DEFINED_BY", prov["entity_id"],
        relationship_status="source_confirmed", evidence_type="curated_mapping",
        extraction_method="rule_mapping",
        evidence_list=[C.evidence(src, quote, "curated_mapping", "relationship")])
    return vt, prov, rel
