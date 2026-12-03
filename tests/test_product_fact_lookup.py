"""Recognition-number product facts from the two structured official sources."""

import json

from src.retrieval.product_fact_lookup import ProductFactIndex, canonical_recognition_no


def _record(root, document_id, row_no, number, name, claim, field):
    source = root / f"{document_id}.json"
    source.write_text("{}", encoding="utf-8")
    path = root / "data" / "data_chunking" / "records" / f"{document_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = {"HF_FNCLTY_MTRAL_RCOGN_NO": number, "RAWMTRL_NM" if field == "PRIMARY_FNCLTY" else "APLC_RAWMTRL_NM": name, field: claim}
    row = {"document_id": document_id, "chunk_id": f"{document_id}:R{row_no:06d}",
           "text": json.dumps(fields, ensure_ascii=False), "source_path": source.name,
           "source_span": f"record {row_no}"}
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps(row, ensure_ascii=False) + "\n")


def test_canonical_recognition_number_rejects_extra_text():
    assert canonical_recognition_no("제2023-040호") == "2023-40"
    assert canonical_recognition_no("기능성원료인정제2023-40호") == "2023-40"
    assert canonical_recognition_no("x2023-40z") is None
    assert canonical_recognition_no("홍삼") is None


def test_duplicate_claim_has_one_fact_and_both_sources(tmp_path):
    _record(tmp_path, "3422fc7d2d8aad23", 1, "제2023-40호", "두충우슬추출복합물(제2023-40호)",
            "(국문) 관절 건강에 도움을 줄 수 있음 (영문) Joint health", "PRIMARY_FNCLTY")
    _record(tmp_path, "389128677e1eb090", 2, "2023-40", "두충우슬추출복합물",
            "관절 건강에 도움을 줄 수 있음", "FNCLTY_CN")
    facts = ProductFactIndex(tmp_path).lookup("2023-040")
    assert len(facts) == 1
    assert facts[0].evidenceId is None
    assert facts[0].evidenceType == "PRODUCT_FACT"
    assert facts[0].applicability == "CONFIRMED"
    assert facts[0].chunkId == "3422fc7d2d8aad23:R000001"
    assert [s.chunkId for s in facts[0].supportingSources] == ["389128677e1eb090:R000002"]


def test_conflicting_ingredient_names_yield_no_fact(tmp_path):
    _record(tmp_path, "3422fc7d2d8aad23", 1, "2007-13", "차조기등복합추출물", "관절 건강", "PRIMARY_FNCLTY")
    _record(tmp_path, "389128677e1eb090", 2, "2007-13", "크레아틴", "근력 개선", "FNCLTY_CN")
    index = ProductFactIndex(tmp_path)
    assert index.lookup("2007-13") == []
    assert index.conflicts["2007-13"] == ["3422fc7d2d8aad23:R000001", "389128677e1eb090:R000002"]


def test_missing_or_invalid_number_yields_no_fact(tmp_path):
    _record(tmp_path, "3422fc7d2d8aad23", 1, "2023-40", "두충우슬추출복합물", "관절 건강", "PRIMARY_FNCLTY")
    (tmp_path / "data" / "data_chunking" / "records" / "389128677e1eb090.jsonl").write_text("", encoding="utf-8")
    index = ProductFactIndex(tmp_path)
    assert index.lookup(None) == []
    assert index.lookup("2024-1") == []
    assert index.lookup("x2023-40") == []


def test_search_contract_returns_product_fact_without_vector_index(tmp_path):
    from src.retrieval.search_evidence import EvidenceSearchService

    _record(tmp_path, "3422fc7d2d8aad23", 1, "2023-40", "두충우슬추출복합물", "관절 건강", "PRIMARY_FNCLTY")
    (tmp_path / "data" / "data_chunking" / "records" / "389128677e1eb090.jsonl").write_text("", encoding="utf-8")
    request = {
        "schemaVersion": "1.0", "requestId": "r1", "runId": "run1", "stage": "AI_SCREENING",
        "claim": {"sentenceId": "s1", "text": "관절 건강", "context": "", "startOffset": 0, "endOffset": 5},
        "product": {"title": "제품", "productCategory": "HEALTH_FUNCTIONAL_FOOD", "mainIngredients": [],
                    "identifiers": {"recognitionNo": "제2023-040호"}},
        "searchTargets": ["PRODUCT_FACT"], "asOfDate": "2026-12-01", "datePolicy": "IN_FORCE",
        "topK": {"PRODUCT_FACT": 5},
    }
    service = EvidenceSearchService(source_root=tmp_path, index_root=tmp_path / "indexes")
    found = service.search_evidence(request)
    assert found.status == "FOUND"
    assert found.targetStatuses["PRODUCT_FACT"].count == 1
    assert found.results[0].chunkId == "3422fc7d2d8aad23:R000001"
    request["product"]["identifiers"] = None
    missing = service.search_evidence(request)
    assert missing.status == "NO_MATCH" and missing.results == []


def test_spelling_variants_of_one_ingredient_are_not_conflicts():
    from src.retrieval.product_fact_lookup import same_ingredient
    assert same_ingredient("루테인 지아잔틴 복합 추출물", "루테인/지아잔틴 복합추출물(기능성원료인정제2008-66호)")
    assert same_ingredient("보리 베타글루칸 추출물",
                           "보리 베타글루칸 추출물(Barley β-glucan Extract)(기능성원료인정제2009-73호)")
    assert same_ingredient("해태올리고펩타이드", "해태올리고펩티드(NORI-PEPTIDE)(기능성원료인정제2009-87호)")
    assert same_ingredient("피크노제놀-프랑스해안송껍질추출물",
                           "피크노제놀-프랑스해안송껍질추출물<PYCNOGENOL>(기능성원료인정제2006-1호)")
    assert not same_ingredient("차조기등복합추출물(기능성원료인정New제2007-13호)", "크레아틴")
    assert not same_ingredient("KANEKA Q10", "빌베리주정추출물")


def test_variant_names_still_return_facts(tmp_path):
    _record(tmp_path, "3422fc7d2d8aad23", 1, "2009-87", "해태올리고펩티드(NORI-PEPTIDE)(기능성원료인정제2009-87호)",
            "(국문) 혈압 조절에 도움 (영문) x", "PRIMARY_FNCLTY")
    _record(tmp_path, "389128677e1eb090", 2, "2009-87", "해태올리고펩타이드", "혈압 조절에 도움", "FNCLTY_CN")
    index = ProductFactIndex(tmp_path)
    assert "2009-87" not in index.conflicts
    assert len(index.lookup("2009-87")) == 1


def test_missing_source_data_fails_instead_of_no_match(tmp_path):
    import pytest
    from src.retrieval.product_fact_lookup import ProductFactSourceMissing
    from src.retrieval.search_evidence import EvidenceSearchService

    _record(tmp_path, "3422fc7d2d8aad23", 1, "2023-40", "두충우슬추출복합물", "관절 건강", "PRIMARY_FNCLTY")
    (tmp_path / "3422fc7d2d8aad23.json").unlink()            # 원본 문서가 없는 환경
    with pytest.raises(ProductFactSourceMissing, match="3422fc7d2d8aad23.json"):
        ProductFactIndex(tmp_path)                             # 389… 레코드 파일도 없음
    request = {
        "schemaVersion": "1.0", "requestId": "r1", "runId": "run1", "stage": "AI_SCREENING",
        "claim": {"sentenceId": "s1", "text": "관절 건강", "context": "", "startOffset": 0, "endOffset": 5},
        "product": {"title": "제품", "productCategory": "HEALTH_FUNCTIONAL_FOOD", "mainIngredients": [],
                    "identifiers": {"recognitionNo": "2023-40"}},
        "searchTargets": ["PRODUCT_FACT"], "asOfDate": "2026-12-01", "datePolicy": "IN_FORCE",
        "topK": {"PRODUCT_FACT": 5},
    }
    result = EvidenceSearchService(source_root=tmp_path, index_root=tmp_path / "indexes").search_evidence(request)
    assert result.status == "FAILED"
    assert result.targetStatuses["PRODUCT_FACT"].failure.code == "SOURCE_NOT_FOUND"
