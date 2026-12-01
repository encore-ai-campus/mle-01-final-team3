"""관계 명칭·방향 일관성: 온톨로지 v1.1 §5 = 추출 코드 = 적재 로더 = CQ 픽스처·Cypher.

기준표는 src/data_extraction/common.RELATION_ENDPOINTS 하나다. 그래프에서만 생기는 관계
(HAS_CHUNK·CITES·ASSERTS·OBJECT·REFERS_TO)와 ProductIngredient 교차 노드는 GRAPH_ONLY 로 따로 둔다
(그래프 스키마 설계서 v1.2 §3.4).
"""
from __future__ import annotations

import glob
import json
import re
from pathlib import Path

import pytest

from src.data_extraction import common as C
from src.data_extraction import llm_ner_re as L
from src.graph_loading import extraction_loader as EL

ROOT = Path(__file__).resolve().parents[1]
CYPHER_DIR = ROOT / "data" / "ontology_validation" / "ontology_cypher"

# 그래프 전용 관계(추출 술어 아님): 이름 → (시작 라벨, 끝 라벨)
GRAPH_ONLY = {
    "HAS_CHUNK": ({"Document"}, {"Chunk"}),
    "CHILD_OF": ({"Chunk"}, {"Chunk"}),
    "CITES": ({"Evidence"}, {"Chunk"}),
    "REFERS_TO": ({"ProductIngredient"}, {"Ingredient"}),
}
# 그래프 라벨 → 추출 entity_type (로더가 출처 단위 Ingredient 를 ProductIngredient 로 넣는다)
LABEL_TO_TYPE = {"ProductIngredient": "Ingredient", "Evidence": "Evidence"}


def graph_edge_ok(rel: str, start: str, end: str) -> bool:
    if rel in GRAPH_ONLY:
        s, o = GRAPH_ONLY[rel]
        return start in s and end in o
    if rel == "CONTAINS" and end == "Ingredient":
        return False  # 그래프에서는 Product -CONTAINS-> ProductIngredient -REFERS_TO-> Ingredient
    return C.endpoint_ok(rel, LABEL_TO_TYPE.get(start, start), LABEL_TO_TYPE.get(end, end))


def test_every_predicate_has_direction():
    assert set(C.RELATION_ENDPOINTS) == C.PREDICATES
    schema = json.loads((ROOT / "data/data_extraction/extraction_result.schema.json").read_text(encoding="utf-8"))
    enums = re.findall(r'"([A-Z][A-Z_]+)"', json.dumps(schema["$defs"]["relationship"]["properties"]["predicate"]))
    assert set(enums) == C.PREDICATES


@pytest.mark.parametrize("pred,s,o,ok", [
    ("ADVERTISED_AS", "Product", "Advertisement", True),
    ("ADVERTISED_AS", "Advertisement", "Product", False),
    ("INDICATES_RISK_OF", "AdvertisementClaim", "ViolationType", True),
    ("INDICATES_RISK_OF", "ReviewDecision", "ViolationType", False),
    ("HAS_CLAIM", "Ingredient", "FunctionalClaim", True),
    ("HAS_CLAIM", "Ingredient", "AdvertisementClaim", False),
    ("EVIDENCE_FROM", "Evidence", "LegalDocument", True),
    ("GROUNDED_IN", "EnforcementAction", "LegalProvision", True),
])
def test_endpoint_ok(pred, s, o, ok):
    assert C.endpoint_ok(pred, s, o) is ok


def _records(path: str):
    text = Path(path).read_text(encoding="utf-8").strip()
    if path.endswith(".jsonl"):
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    obj = json.loads(text)
    return obj if isinstance(obj, list) else (obj.get("examples") or [obj])


def test_saved_extraction_results_follow_directions():
    seen = 0
    for path in glob.glob(str(ROOT / "data/data_extraction/extraction_result_*")):
        for rec in _records(path):
            types = {e["entity_id"]: e["entity_type"] for e in rec.get("entities", [])}
            for r in rec.get("relationships", []):
                seen += 1
                assert C.endpoint_ok(r["predicate"], types.get(r["subject_id"]), types.get(r["object_id"])), (path, r)
    assert seen > 0


def test_cq_fixture_follows_directions():
    fx = json.loads((ROOT / "data/ontology_validation/sample_fixture.json").read_text(encoding="utf-8"))
    label = {n["key"]: n["label"] for n in fx["nodes"]}
    for r in fx["relationships"]:
        start = label.get(r["from"])
        end = label.get(r["to"], "ViolationType")  # 위반 유형은 법령 시드(seed_legal)가 만든다
        assert graph_edge_ok(r["type"], start, end), r


_NODE = r"\((\w*)(?::(\w+))?[^()]*\)"
_EDGE = re.compile(_NODE + r"\s*(<?)-\[\w*:(\w+)[^\]]*\]-(>?)\s*(?=" + _NODE + ")")


# 옛 방향 관계를 찾아 지우는 정리 스크립트는 일부러 옛 패턴을 쓴다.
LEGACY_CLEANUP = {"migrate_schema_v1_1.cypher", "seed_fixture_cleanup.cypher"}


@pytest.mark.parametrize("path", sorted(p for p in CYPHER_DIR.glob("*.cypher") if p.name not in LEGACY_CLEANUP),
                         ids=lambda p: p.name)
def test_cypher_patterns_follow_directions(path):
    text = path.read_text(encoding="utf-8")
    var_label = {v: lab for v, lab in re.findall(r"\((\w+):(\w+)", text)}
    for m in _EDGE.finditer(text):
        sv, sl, back, rel, fwd = m.group(1, 2, 3, 4, 5)
        tail = re.match(_NODE, text[m.end():])
        ov, ol = tail.group(1), tail.group(2)
        sl, ol = sl or var_label.get(sv), ol or var_label.get(ov)
        if not (sl and ol):
            continue
        if back and not fwd:
            sl, ol = ol, sl
        assert graph_edge_ok(rel, sl, ol), f"{path.name}: ({sl})-[:{rel}]->({ol})"


def test_llm_drops_reversed_relationship():
    chunk = {"document_id": "d", "chunk_id": "d:C1", "chunk_type": "guide", "text": "제품 A 광고 B"}
    llm = L.LLMExtraction(
        entities=[L.LLMEntity(temp_id="e1", entity_type="Product", mention="제품 A", evidence_quote="제품 A"),
                  L.LLMEntity(temp_id="e2", entity_type="Advertisement", mention="광고 B", evidence_quote="광고 B")],
        relationships=[L.LLMRel(subject="e2", predicate="ADVERTISED_AS", object="e1"),
                       L.LLMRel(subject="e1", predicate="ADVERTISED_AS", object="e2")])
    out = L._to_result(chunk, llm)
    assert len(out["relationships"]) == 1
    rel = out["relationships"][0]
    types = {e["entity_id"]: e["entity_type"] for e in out["entities"]}
    assert (types[rel["subject_id"]], types[rel["object_id"]]) == ("Product", "Advertisement")
    # 텍스트에서 뽑을 수 있는 관계는 모두 방향과 함께 프롬프트에 있고, 백엔드 전용 개체는 허용 유형에 없다
    assert all(sig in L.SYSTEM_PROMPT for sig in C.relation_signatures() if sig.split(":")[0] in L.PRED_ENUM)
    assert not (L.BACKEND_ONLY & L.LLM_ENTITY_TYPES)


def test_llm_drops_backend_only_entity_types():
    chunk = {"document_id": "d", "chunk_id": "d:C1", "chunk_type": "guide", "text": "심의 판정 결과"}
    llm = L.LLMExtraction(entities=[L.LLMEntity(temp_id="e1", entity_type="ReviewDecision", mention="심의 판정",
                                                evidence_quote="심의 판정")])
    assert L._to_result(chunk, llm)["entities"] == []


def test_pattern_extractor_joins_wrapped_quotes_without_bridging():
    from src.data_extraction import pattern_extractor as PE
    text = "▶ ‘삭센다’, ‘카리토\n포텐’, ‘카베진’ 등 의약품\n제품명’으로 광고\n▶ 한약 처방명인 ‘공진단’ 등 ‘중성\n지방’"
    got = [e["expression"] for e in PE.extract_expressions(text)]
    for want in ("삭센다", "카리토 포텐", "카베진", "공진단", "중성 지방"):
        assert want in got, (want, got)
    assert not any("광고" in g or "," == g for g in got), got


def test_ocr_verify_keeps_candidate_without_verdict():
    from src.data_extraction import llm_verify as LV
    rec = {"entities": [
        {"entity_id": "case:1", "entity_type": "Case", "mention": "c", "attributes": {}, "evidence": [{"quote": "'감기'"}]},
        {"entity_id": "claim:1", "entity_type": "AdvertisementClaim", "mention": "감기", "attributes": {}, "evidence": []}],
        "relationships": [{"subject_id": "case:1", "object_id": "claim:1", "predicate": "CONTAINS_EXPRESSION"}]}
    out = LV.apply_verdicts(rec, {})
    claim = [e for e in out["entities"] if e["entity_type"] == "AdvertisementClaim"]
    assert claim and claim[0]["attributes"]["llm_verdict"] == "missing" and len(out["relationships"]) == 1


def test_i0030_product_uses_individual_ingredient_fields():
    from src.data_extraction import structured_mapper as SM
    fields = {"PRDLST_REPORT_NO": "1", "PRDLST_NM": "제품", "RAWMTRL_NM": "홍삼제품",
              "INDIV_RAWMTRL_NM": "홍삼추출농축액", "ETC_RAWMTRL_NM": "저당(저감미당), 식물혼합농축액(대추60%,구기자12%)",
              "CAP_RAWMTRL_NM": ""}
    assert SM.product_ingredient_fields(fields) == [("INDIV_RAWMTRL_NM", "functional"), ("ETC_RAWMTRL_NM", "other")]
    assert SM._split_ingredients(fields["ETC_RAWMTRL_NM"]) == ["저당(저감미당)", "식물혼합농축액(대추60%,구기자12%)"]
    assert SM.product_ingredient_fields({"RAWMTRL_NM": "덱스트린"}) == [("RAWMTRL_NM", "unspecified")]


def test_loader_skips_wrong_direction():
    src = {"document_id": "d", "chunk_id": "d:C1", "chunk_type": "guide"}
    ent = lambda i, t: {"entity_id": i, "entity_type": t, "mention": i, "official_id": None,  # noqa: E731
                        "attributes": {}, "evidence": []}
    rel = lambda s, o: {"relationship_id": f"r:{s}:{o}", "subject_id": s, "predicate": "ADVERTISED_AS",  # noqa: E731
                        "object_id": o, "relationship_status": "source_confirmed", "evidence": []}
    record = {"source": src, "entities": [ent("product:p1", "Product"), ent("advertisement:a1", "Advertisement")],
              "relationships": [rel("advertisement:a1", "product:p1"), rel("product:p1", "advertisement:a1")]}
    _, rels, stats = EL.record_rows(record, evidence_mode="none")
    adv = [r for r in rels if r["type"] == "ADVERTISED_AS"]
    assert len(adv) == 1 and adv[0]["from"][0] == "Product"
    assert stats["wrong_direction:ADVERTISED_AS"] == 1


def test_source_ref_carries_law_name_and_effective_date():
    from src.data_extraction import source_meta as SM
    docs = json.loads(SM.META_PATH.read_text(encoding="utf-8"))["documents"]
    legal = {k: v for k, v in docs.items() if v["law_name"]}
    assert legal, "document_source_meta.json 비어 있음"
    # 시행일 값에는 항상 근거가 있고, 근거 없는 값은 없다
    for v in legal.values():
        assert (v["effective_from"] is None) == (v["effective_from_basis"] == "unknown"), v
    ref = C.source_ref({"document_id": "35c6eb7df4669a2b", "chunk_id": "35c6eb7df4669a2b:A001", "chunk_type": "article"})
    assert ref["law_name"] == "식품위생법" and ref["effective_from"] and ref["effective_from_basis"] == "parsed_json"
    nonlegal = next(k for k, v in docs.items() if v["document_status"] == "not_applicable")
    ref = C.source_ref({"document_id": nonlegal, "chunk_id": nonlegal + ":R1", "chunk_type": "record"})
    assert ref["law_name"] is None and ref["effective_from_basis"] == "not_applicable"


def test_functional_ingredient_without_claim_text_has_no_placeholder_claim():
    from src.data_extraction import structured_mapper as SM
    chunk = {"document_id": "389128677e1eb090", "chunk_id": "389128677e1eb090:R9", "chunk_type": "record",
             "text": json.dumps({"HF_FNCLTY_MTRAL_RCOGN_NO": "2023-40", "FNCLTY_CN": "",
                                 "APLC_RAWMTRL_NM": "두충우슬추출복합물(KGC08EA)"}, ensure_ascii=False)}
    out = SM.extract(chunk)
    assert [e["entity_type"] for e in out["entities"]] == ["Ingredient"] and out["relationships"] == []


def test_mock_verify_keeps_spaced_expressions_and_drops_ocr_garbage():
    from src.data_extraction import llm_verify as LV
    for ok in ("당뇨에 좋은 차", "목 염증을 가라앉힘", "인간 성장 호르몬(HGH)의 방출을 자극", "멜라토닌 효능·효과", "다이어트"):
        assert not LV._looks_garbled(ok), ok
    for bad in ("롤印", "Ilo곰88", "|o을", "abc"):
        assert LV._looks_garbled(bad), bad
