"""법조항 추출(결정론 규칙).

두 가지 용도:
1. law 문서 청크(article/item/paragraph/subitem) → LegalProvision + LegalDocument + PART_OF
   LegalProvision 키 = provision_id(document_id:chunk_id, 스키마 v1.1) — 문서 버전별 노드
2. 임의 텍스트의 법조항 인용 파싱(예: 식품안전나라 LAWORD_CD_NM, 위반유형 코드) →
   citation_key 로 provision_index 를 찾아 원문 조항 노드에 GROUNDED_IN/DEFINED_BY 연결.
   원문 코퍼스에 없는 조항(예: 식품위생법)은 노드를 만들지 않고 인용 정보만 속성으로 남긴다.

인용 예: "제8조제1항제5호", "축산물 위생관리법 제27조(허가의 취소 등) 3항1호"
"""
from __future__ import annotations

import csv
import re
from functools import lru_cache
from pathlib import Path

from . import common as C
from . import normalization as N
from . import provision_index as PI

# 법령명: 「...」 또는 조문 앞의 '...법/시행령/시행규칙/고시' 명칭
# 법령명 뒤에 '[별표 N] 제목(제M조 관련)'이 끼어도 그 별표가 딸린 조(제M조)의 법령명으로 본다
LAW_NAME_RE = re.compile(r"(?:「([^」]+)」|([가-힣·\s]+?(?:법|법률|시행령|시행규칙|고시|규정|기준)))"
                         r"(?=\s*(?:\[별표\s*\d+[^\]]*\][^()]{0,40}\()?\s*제?\s*\d+\s*조)")
# 조 뒤 항·호를 찾을 구간: 조 제목 괄호를 건너뛰고, 다른 인용이 시작되는 곳(및·또는·쉼표·별표·「)에서 자른다
_TITLE_PAREN_RE = re.compile(r"^\s*\([^)]*\)")
_WINDOW_STOP_RE = re.compile(r"별표|「|\s및\s|\s또는\s|,|;|이\s*규칙|이\s*영|같은\s*법")
ARTICLE_RE = re.compile(r"제\s*(\d+)\s*조(?:의\s*(\d+))?")
PARA_RE = re.compile(r"(?:제\s*)?(\d+)\s*항")
ITEM_RE = re.compile(r"(?:제\s*)?(\d+)\s*(?:호\s*의\s*(\d+)|의\s*(\d+)\s*호|호)")
# 목 글자(가~하)만, 앞이 한글이면 호(…호가목)일 때만 — "품목"·"항목"·"조사목적"을 목으로 읽지 않는다
SUBITEM_RE = re.compile(r"(?:(?<=호)|(?<![가-힣]))([가나다라마바사아자차카타파하])\s*목")
_NEW_SUBSECTION_RE = re.compile(r"(?m)^\s*[가나다라마바사아자차카타파하]\s*[.)]")


def parse_citations(text: str) -> list[dict]:
    """텍스트에서 법조항 인용을 찾는다. 조 단위로 끊어 각 인용의 법령명·조·항·호를 반환."""
    citations = []
    for m in ARTICLE_RE.finditer(text):
        start, end = m.span()
        window = _TITLE_PAREN_RE.sub("", text[end:end + 120])
        stop = _WINDOW_STOP_RE.search(window)
        window = (window[:stop.start()] if stop else window)[:25]  # 조 뒤 짧은 구간에서 항/호를 찾는다
        # 법령명: 조 앞쪽에서 가장 가까운 매치(전체 텍스트에서 end<=start 중 마지막)
        law = None
        law_end = None
        for lm in LAW_NAME_RE.finditer(text):
            if lm.end() <= start:
                law = (lm.group(1) or lm.group(2) or "").strip()
                law_end = lm.end()
            else:
                break
        # A new lettered annex item begins a new rule. Do not carry a law name
        # from item 4)'s citation into following items such as "다. 제2조".
        if law_end is not None and _NEW_SUBSECTION_RE.search(text[law_end:start]):
            law = None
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
            "item_sub": int(item.group(2) or item.group(3)) if item and (item.group(2) or item.group(3)) else None,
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


REGISTRY_PATH = Path(__file__).resolve().parents[2] / "data" / "document_registry.csv"


@lru_cache(maxsize=1)
def _registry_titles() -> dict[str, str]:
    """document_id → 문서 제목(document_registry.csv). 파일이 없으면 빈 dict."""
    if not REGISTRY_PATH.exists():
        return {}
    with REGISTRY_PATH.open(encoding="utf-8-sig", newline="") as fh:
        return {r["document_id"]: r["title"].strip() for r in csv.DictReader(fh) if r.get("title")}


def law_name_for_document(document_id: str) -> str | None:
    """법령 원문 문서의 표준 법령명(레지스트리 제목 기준)."""
    return N.canonical_law_name(_registry_titles().get(document_id))


def _provision_label(cit: dict) -> str:
    s = f"제{cit['article']}조"
    if cit.get("article_sub"):
        s += f"의{cit['article_sub']}"
    if cit.get("paragraph"):
        s += f" 제{cit['paragraph']}항"
    if cit.get("item"):
        s += f" 제{cit['item']}호"
        if cit.get("item_sub"):
            s += f"의{cit['item_sub']}"
    if cit.get("subitem"):
        s += f" {cit['subitem']}목"
    return s


def _provision(provision_id: str, document_id: str, cit: dict, src: dict, quote: str, etype: str) -> dict:
    """LegalProvision 엔티티. 키 = provision_id(document_id:chunk_id, 스키마 v1.1) → 원문 청크 하나 = 노드 하나."""
    prov_id, scope = N.global_id("LegalProvision", provision_id)
    attrs = {k: cit[k] for k in ("article", "article_sub", "paragraph", "item", "item_sub", "subitem") if cit.get(k) is not None}
    attrs.update({"provision_id": provision_id, "document_id": document_id, "identity_scope": scope})
    if cit.get("law_name"):
        attrs["law_name"] = cit["law_name"]
    key = N.citation_key(cit)
    if key:
        attrs["citation_key"] = key
    label = _provision_label(cit)
    return C.entity(
        prov_id, "LegalProvision", label,
        normalized_value=(f"{cit['law_name']} {label}" if cit.get("law_name") else label),
        official_id=provision_id, attributes=attrs, extraction_status="source_confirmed",
        evidence_list=[C.evidence(src, quote, etype, "entity_mention")],
    )


# 해석 상태. 앞의 둘만 원문 조항 노드에 연결된다.
RESOLVED = ("resolved", "resolved_parent")
# 정확한 조항 청크가 없을 때 올라가는 순서: 목 → 호 → 항 (조·조의는 바꾸지 않는다)
_PARENT_STEPS = ("subitem", "item", "paragraph")


def resolve_citation(cit: dict, *, context_law: str | None = None) -> dict:
    """인용 → 원문 조항 해석 결과.

    resolution:
      resolved         원문 조항 청크를 정확히 찾음
      resolved_parent  그 단위(목·호·항) 청크가 없어 원문의 상위 조항에 연결(matched_key 에 실제 키)
      not_in_corpus    법령명은 알지만 원문 코퍼스에 그 법의 조항이 없음
      law_unresolved   법령명 판독 불가('법'·'동법' 등인데 앞 문맥에 법령명도 없음)
    law_source: explicit(인용에 법령명 있음) | inherited(법령명 없음·지시어 → 앞 인용 또는 context_law 의 법령명)

    context_law: 같은 텍스트에서 앞서 해석된 법령명. '법'·'같은 법'·'동법' 은 이 법령(하위 법령이면 모법)으로 본다.
    """
    raw_law = cit.get("law_name")
    law = N.canonical_law_name(raw_law) if cit.get("law_name_trusted") else N.resolve_law_name(raw_law)
    law_source = "explicit"
    # 법령명이 아예 없거나('제75조') 지시어('법'·'같은 법')면 앞에서 확인된 법령을 이어받는다
    if not law and context_law and (not raw_law or N.is_law_referent(raw_law)):
        law, law_source = N.base_law_name(context_law), "inherited"
    norm = {**cit, "law_name": law, "law_name_trusted": True}
    out = {"label": _provision_label(norm), "law_name": law, "citation_key": N.citation_key(norm),
           "law_source": law_source}
    if raw_law and (not law or law_source == "inherited"):
        out["law_name_raw"] = raw_law
    if not law:
        return {**out, "resolution": "law_unresolved", "citation": norm}
    hit = PI.resolve(out["citation_key"])
    if hit:
        return {**out, "resolution": "resolved", "citation": norm, **hit}
    parent = dict(norm)
    for field in _PARENT_STEPS:
        if parent.get(field) is None:
            continue
        parent[field] = None
        key = N.citation_key(parent)
        hit = PI.resolve(key)
        if hit:
            # 노드는 상위 조항이므로 엔티티 속성도 상위 조항 기준(원래 인용은 citation_key 로 남는다)
            return {**out, "resolution": "resolved_parent", "matched_key": key, "citation": dict(parent), **hit}
    return {**out, "resolution": "not_in_corpus", "citation": norm}


def resolve_citations(cits: list[dict], context_law: str | None = None) -> list[dict]:
    """같은 텍스트의 인용들을 순서대로 해석한다. 지시어('법' 등)는 바로 앞에서 법령명이 확인된 인용을 이어받는다.

    context_law: 텍스트 밖에서 이미 아는 법령(예: 처분 레코드의 위반 법령 필드). 첫 지시어가 이어받는다.
    """
    results = []
    for cit in cits:
        res = resolve_citation(cit, context_law=context_law)
        if res.get("law_name"):
            context_law = res["law_name"]
        results.append(res)
    return results


def provision_entity_for(res: dict, src: dict, quote: str) -> dict | None:
    """해석 결과 → 원문 조항 LegalProvision 엔티티. 원문에 연결되지 않았으면 None."""
    if res["resolution"] not in RESOLVED:
        return None
    return _provision(res["provision_id"], res["document_id"], res["citation"], src, quote, "curated_mapping")


def cited_provision_entity(cit: dict, src: dict, quote: str) -> tuple[dict | None, dict]:
    """인용 한 건 → (원문 조항 LegalProvision 엔티티 | None, 해석 결과).

    원문 코퍼스에서 찾은 조항만 노드로 만든다(법조항 청크에서 나온 노드와 같은 ID → 그래프에서 병합).
    못 찾으면 None: 원문 없는 '가짜 조항 노드'를 만들지 않고, 호출한 쪽이 인용 정보만 속성으로 남긴다.
    """
    res = resolve_citation(cit)
    return provision_entity_for(res, src, quote), res


CITATION_SEP = " ; "


def citation_ref(res: dict) -> str:
    """인용 한 건을 문자열로: citation_key, 법령명 판독 불가면 '원문법령명 제N조…'."""
    return res.get("citation_key") or f"{res.get('law_name_raw') or '?'} {res['label']}"


def citation_attributes(results: list[dict], prefix: str) -> dict:
    """인용 해석 결과를 엔티티 속성으로(스키마·Neo4j 속성은 스칼라만 → 같은 순서의 문자열 둘).

    {prefix}_refs        : citation_key(또는 판독 불가 원문) 목록, ' ; ' 구분
    {prefix}_resolutions : resolved | resolved_parent | not_in_corpus | law_unresolved 목록, 같은 순서
    {prefix}_law_sources : explicit | inherited 목록, 같은 순서
    """
    if not results:
        return {}
    return {f"{prefix}_refs": CITATION_SEP.join(citation_ref(r) for r in results),
            f"{prefix}_resolutions": CITATION_SEP.join(r["resolution"] for r in results),
            f"{prefix}_law_sources": CITATION_SEP.join(r.get("law_source", "explicit") for r in results)}


def from_law_chunk(chunk: dict) -> dict | None:
    """law 문서의 조문 청크 → LegalProvision + LegalDocument + PART_OF(조항 N : 문서 버전 1)."""
    from fvsrc.data_chunking.law_positions import normalize_positions
    chunk = next(normalize_positions([chunk]))
    if chunk.get("article") is None or chunk.get("chunk_type") not in PI.LEGAL_CHUNK_TYPES:
        return None
    src = C.source_ref(chunk)
    text = chunk.get("text", "")
    doc_key = chunk["document_id"]
    law_name = law_name_for_document(doc_key)
    cit = {
        "law_name": law_name, "law_name_trusted": True, "article": chunk["article"], "article_sub": chunk.get("article_sub"),
        "paragraph": chunk.get("paragraph"), "item": chunk.get("item"), "item_sub": chunk.get("item_sub"),
        "subitem": chunk.get("subitem"),
    }
    prov = _provision(PI.provision_id_for_chunk(doc_key, chunk["chunk_id"]), doc_key, cit, src, text, "direct_text")
    prov["attributes"]["full_text"] = text[:300]  # 버전별 노드이므로 원문을 속성으로 둘 수 있다
    doc_id, doc_scope = N.global_id("LegalDocument", doc_key)
    doc = C.entity(
        doc_id, "LegalDocument", law_name or (chunk.get("source_path") or doc_key).split("/")[-1],
        normalized_value=law_name, official_id=doc_key,
        attributes={"identity_scope": doc_scope},
        evidence_list=[C.evidence(src, text, "structured_field", "entity_mention")],
    )
    rel = C.relationship(
        f"rel:part-of:{prov['entity_id']}:{doc_id}", prov["entity_id"], "PART_OF", doc_id,
        relationship_status="source_confirmed", evidence_type="structured_field",
        extraction_method="structured_field_mapping",
        evidence_list=[C.evidence(src, text, "structured_field", "relationship")],
    )
    return C.result(chunk, f"ex-law-{chunk['chunk_id']}", [prov, doc], [rel])


VIOLATION_MAPPING_PATH = Path(__file__).resolve().parents[2] / "data" / "ontology_validation" / "law_violation_mapping.json"


@lru_cache(maxsize=1)
def _violation_mapping() -> dict:
    """시행령 별표1 코드표(백엔드 VIOLATION_CODES / 설계서 부록 D 기준)."""
    import json
    return json.loads(VIOLATION_MAPPING_PATH.read_text(encoding="utf-8"))


def violation_rule_version() -> str:
    """스키마 v1.1 ViolationType 키(code + rule_version)의 버전. CQ 시드와 같은 규칙."""
    amended = _violation_mapping().get("decree", {}).get("amended")
    return f"시행령 별표1({amended})" if amended else "시행령 별표1"


def violation_code_for_law_item(item: int | None) -> dict | None:
    """법 제8조제1항 제N호 → 위반 코드. 그 호에 코드가 하나뿐이고 목 구분이 없을 때만(3·6·8·법8-1-9·법8-1-10).

    1·2·4·5·7호처럼 별표1 목으로 나뉘는 호는 조항만으로 코드를 정할 수 없으므로 None(추정 금지).
    """
    if item is None:
        return None
    entries = [e for e in _violation_mapping()["violation_codes"]
               if e["law_item"] == item and e.get("status", "active") == "active"]
    if len(entries) == 1 and not entries[0].get("mok"):
        return entries[0]
    return None


def violation_entity(code: str, src: dict, quote: str, *, status: str = "active",
                     deprecated_on: str | None = None) -> dict:
    """시행령 별표1 코드로 ViolationType 엔티티. 키=코드(official), 폐기는 삭제 대신 상태 속성."""
    vt_id, scope = N.global_id("ViolationType", code)  # R2: 키 = 시행령 별표1 코드
    attrs = {"source_code": code, "code_system": N.VIOLATION_CODE_SYSTEM, "status": status,
             "identity_scope": scope}
    if deprecated_on:
        attrs["deprecated_on"] = deprecated_on
    return C.entity(vt_id, "ViolationType", code, normalized_value=code, official_id=code,
                    attributes=attrs,
                    evidence_list=[C.evidence(src, quote, "curated_mapping", "entity_mention")])


def violation_with_provision(code: str, src: dict, quote: str, *, status: str = "active",
                             deprecated_on: str | None = None):
    """별표1 코드 → (ViolationType, LegalProvision|None, DEFINED_BY rel|None).

    R2 확인①(코드 앞 숫자=법 제8조1항 호)에 따라 원문 조항(현행 버전)을 찾아 DEFINED_BY 를 만든다.
    색인에 원문 조항이 없으면 DEFINED_BY 를 만들지 않고 ViolationType 속성에 인용만 남긴다.
    """
    vt = violation_entity(code, src, quote, status=status, deprecated_on=deprecated_on)
    cit = N.violation_code_to_citation(code)
    if not cit:
        return vt, None, None
    prov, res = cited_provision_entity({**cit, "law_name_trusted": True}, src, quote)
    vt["attributes"].update(citation_attributes([res], "defined_by_citation"))
    if prov is None:
        return vt, None, None
    rel = C.relationship(
        f"rel:defined-by:{vt['entity_id']}:{prov['entity_id']}", vt["entity_id"], "DEFINED_BY", prov["entity_id"],
        relationship_status="source_confirmed", evidence_type="curated_mapping",
        extraction_method="rule_mapping",
        evidence_list=[C.evidence(src, quote, "curated_mapping", "relationship")])
    return vt, prov, rel
