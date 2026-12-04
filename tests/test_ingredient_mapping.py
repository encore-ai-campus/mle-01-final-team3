"""표준 원료 매핑(D6): 마스터 색인·매칭 규칙·REFERS_TO 적재 행."""
import json

from src.graph_loading import extraction_loader as EL
from src.graph_loading import ingredient_mapping as IM

RAW = IM.RAW_MATERIAL_DOC
FUNC = IM.FUNCTIONAL_DOCS[0]


def raw_chunk(n, name, alias=None, part="열매"):
    cid = f"{RAW}:R{n:07d}"
    fields = {"LCLAS_NM": "식품원료(A코드)", "MLSFC_NM": "식물", "RPRSNT_RAWMTRL_NM": name,
              "RAWMTRL_NCKNM": alias, "REGN_CD_NM": part}
    return {"document_id": RAW, "chunk_id": cid, "chunk_type": "record", "text": json.dumps(fields, ensure_ascii=False),
            "source_path": "x.jsonl", "source_page": None}


def func_chunk(n, name, recog):
    cid = f"{FUNC}:R{n:06d}"
    fields = {"HF_FNCLTY_MTRAL_RCOGN_NO": recog, "RAWMTRL_NM": name,
              "PRIMARY_FNCLTY": "(국문) 체지방 감소에 도움을 줄 수 있음\n(영문) x"}
    return {"document_id": FUNC, "chunk_id": cid, "chunk_type": "record", "text": json.dumps(fields, ensure_ascii=False),
            "source_path": "y.json", "source_page": None}


INDEX = IM.MasterIndex.from_chunks([
    raw_chunk(1, "마늘", alias="대산, 호산"),
    raw_chunk(2, "대파", part="잎"),
    raw_chunk(3, "실파", alias="대파"),          # 이명 '대파' — 대표명 일치가 우선
    raw_chunk(4, "사과", part="열매"),
    raw_chunk(5, "사과", part="껍질"),           # 같은 대표명 두 건 → 애매
    raw_chunk(6, "비타민B2"),
    raw_chunk(7, "바나바잎 추출물"),
    func_chunk(1, "강황추출물(제2023-5호)", "2023-5"),
])


def test_master_ids_match_extraction_ids():
    garlic = INDEX.match("마늘").masters[0]
    assert garlic.ingredient_id.startswith("ingredient:") and RAW in garlic.ingredient_id
    turmeric = INDEX.match("강황추출물").masters[0]
    assert turmeric.ingredient_id == "ingredient:인정:2023-5"
    assert turmeric.name == "강황추출물"                     # 인정번호 꼬리 제거


def test_rules():
    assert (INDEX.match(" 마 늘 ").status, INDEX.match(" 마 늘 ").rule) == ("matched", "exact_name")
    assert INDEX.match("호산").rule == "exact_name"            # 이명
    assert INDEX.match("대파").masters[0].name == "대파"       # 대표명 > 이명
    assert INDEX.match("강황추출물(기능성원료인정제2023-5호)").rule == "recognition_no"
    assert INDEX.match("바나바잎 추출물(고시형)").rule == "base_name"
    assert INDEX.match("마늘(국산 50%)").rule == "base_name"
    assert INDEX.match("비타민B2(리보플라빈)").rule == "outer_name"
    amb = INDEX.match("사과")
    assert amb.status == "ambiguous" and len(amb.masters) == 2
    assert INDEX.match("수크랄로스").status == "unmatched"


def test_unknown_recognition_number_falls_back_to_name():
    assert INDEX.match("마늘(제2099-1호)").status == "matched"


PSRC = {"document_id": "pdoc", "chunk_id": "pdoc:R1", "chunk_type": "record", "source_path": "p.json",
        "source_page": None, "source_span": "record 1"}


def product_record(*names):
    ents = [{"entity_id": "product:p1", "entity_type": "Product", "mention": "제품", "official_id": "p1",
             "attributes": {"identity_scope": "official"}, "extraction_status": "source_confirmed", "evidence": []}]
    rels = []
    for i, name in enumerate(names, 1):
        iid = f"ingredient:pdoc!pdoc%3AR1!ingredient:{i:02d}"
        ents.append({"entity_id": iid, "entity_type": "Ingredient", "mention": name, "official_id": None,
                     "attributes": {"identity_scope": "source_local", "ingredient_role": "other"},
                     "extraction_status": "source_confirmed", "evidence": []})
        rels.append({"relationship_id": f"r{i}", "subject_id": "product:p1", "predicate": "CONTAINS", "object_id": iid,
                     "relationship_status": "source_confirmed", "evidence_type": "structured_field",
                     "extraction_method": "structured_field_mapping",
                     "evidence": [{"source": PSRC, "quote": "q", "evidence_type": "structured_field"}]})
    return {"source": PSRC, "entities": ents, "relationships": rels}


def test_loader_creates_refers_to_only_for_unique_match(tmp_path):
    path = tmp_path / "ex.jsonl"
    path.write_text(json.dumps(product_record("마늘", "사과", "수크랄로스", "강황추출물(제2023-5호)"),
                               ensure_ascii=False) + "\n", encoding="utf-8")
    report = tmp_path / "report.jsonl"
    out = EL.load([path], None, ingredient_index=INDEX, mapping_report=report)
    m = out["ingredient_mapping"]
    assert m["by_status"] == {"matched": 2, "ambiguous": 1, "unmatched": 1}
    assert m["matched_by_rule"] == {"exact_name": 1, "recognition_no": 1}
    assert out["relationship_rows"]["ProductIngredient-REFERS_TO->Ingredient"] == 2
    # 마스터 노드도 원본 레코드에서 함께 만든다(표본에 없어도 고립·미추적 없이)
    assert out["unique_nodes"]["Ingredient"] == 2
    assert out["relationship_rows"]["Evidence-CITES->Chunk"] >= 4          # 제품 청크 + 마스터 청크
    assert out["relationship_rows"]["Ingredient-HAS_CLAIM->FunctionalClaim"] == 1
    rows = [json.loads(line) for line in report.read_text(encoding="utf-8").splitlines()]
    assert {r["status"] for r in rows} == {"matched", "ambiguous", "unmatched"}
    assert all(r["review"] == "미검수" for r in rows)


def test_refers_to_props_mark_rule_candidate():
    pi = {"label": "ProductIngredient", "key": {"ingredient_occurrence_id": "ing:x"},
          "props": {"name": "마늘", "source_chunk_id": "pdoc:R1"}}
    nodes, rels = IM.refers_to_rows(pi, INDEX.match("마늘").masters[0], "exact_name")
    refers = next(r for r in rels if r["type"] == "REFERS_TO")
    assert refers["props"]["status"] == "CANDIDATE"
    assert refers["props"]["verification_status"] == "RULE_MATCHED"
    assert refers["props"]["mapping_status"] == "exact_name"
    assert {r["to"][1]["chunk_id"] for r in rels if r["type"] == "CITES"} == {"pdoc:R1", f"{RAW}:R0000001"}


def test_mapping_only_skips_base_load(tmp_path):
    path = tmp_path / "ex.jsonl"
    path.write_text(json.dumps(product_record("마늘"), ensure_ascii=False) + "\n", encoding="utf-8")
    out = EL.load([path], None, ingredient_index=INDEX, mapping_only=True)
    assert "Product-CONTAINS->ProductIngredient" not in out["relationship_rows"]
    assert out["relationship_rows"]["ProductIngredient-REFERS_TO->Ingredient"] == 1


def test_mapping_flushes_first_match_before_reading_next_record(tmp_path, monkeypatch):
    path = tmp_path / "many.jsonl"
    path.write_text("\n".join(json.dumps(product_record("마늘"), ensure_ascii=False)
                              for _ in range(2)) + "\n", encoding="utf-8")
    loader = EL.Loader(batch_size=1)
    original = EL.iter_records

    def guarded_records(paths, **kwargs):
        for index, record in enumerate(original(paths, **kwargs)):
            if index == 1:
                assert loader.written[("rel", "REFERS_TO", "ProductIngredient", "Ingredient")] == 1
            yield record

    monkeypatch.setattr(EL, "iter_records", guarded_records)
    result = EL.map_ingredients([path], loader, INDEX, report_path=tmp_path / "mapping.jsonl")
    assert result["by_status"] == {"matched": 1}


def test_d8_official_product_row_is_product_ingredient_per_product():
    """인정번호가 있는 제품 원재료도 ProductIngredient(제품별 행), 표준 원료와는 REFERS_TO(팀 결정 2026-12-02)."""
    rec = product_record()
    rec["entities"].append({"entity_id": "ingredient:인정:2023-5", "entity_type": "Ingredient", "mention": "강황추출물",
                            "official_id": "2023-5", "attributes": {"identity_scope": "official"},
                            "extraction_status": "source_confirmed", "evidence": []})
    rec["relationships"].append({**product_record("x")["relationships"][0], "relationship_id": "r9",
                                 "object_id": "ingredient:인정:2023-5"})
    nodes, rels, _ = EL.record_rows(rec)
    pi = [n for n in nodes if n["label"] == "ProductIngredient"]
    assert pi and pi[0]["key"] == {"ingredient_occurrence_id": "ingredient:인정:2023-5@pdoc:R1"}
    assert not [n for n in nodes if n["label"] == "Ingredient"]
    assert any(r["type"] == "CONTAINS" and r["to"][0] == "ProductIngredient" for r in rels)
    match = INDEX.match("강황", official_id=pi[0]["props"]["official_id"])
    assert (match.status, match.rule) == ("matched", "recognition_no")


def test_llm_product_row_without_scope_is_product_ingredient():
    rec = product_record()
    rec["entities"].append({"entity_id": "ingredient:llm!1", "entity_type": "Ingredient", "mention": "홍삼",
                            "official_id": None, "attributes": {}, "extraction_status": "uncertain", "evidence": []})
    rec["relationships"].append({**product_record("x")["relationships"][0], "relationship_id": "r9",
                                 "object_id": "ingredient:llm!1"})
    nodes, _, _ = EL.record_rows(rec)
    assert [n["key"] for n in nodes if n["label"] == "ProductIngredient"] == \
        [{"ingredient_occurrence_id": "ingredient:llm!1@pdoc:R1"}]
