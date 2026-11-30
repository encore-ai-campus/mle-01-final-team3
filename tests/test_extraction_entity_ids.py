import unittest

from src.data_extraction import legal_parser as L
from src.data_extraction import structured_mapper as SM
from src.data_extraction.normalization import (
    canonical_id,
    global_id,
    normalize_recognition_no,
    provision_key,
    resolve_law_name,
    source_scope_key,
    violation_code_to_citation,
)


def _src(doc="doc-a", chunk="doc-a:PG001:S0001"):
    return {"document_id": doc, "chunk_id": chunk}


class TestSourceScopedIds(unittest.TestCase):
    def test_entity_id_is_deterministic_and_source_scoped(self):
        first = canonical_id("Ingredient", source_scope_key="doc-a:chunk-1:01")
        repeated = canonical_id("Ingredient", source_scope_key="doc-a:chunk-1:01")
        other_source = canonical_id("Ingredient", source_scope_key="doc-b:chunk-1:01")

        self.assertEqual(first, repeated)
        self.assertEqual(first[0], "ingredient:doc-a:chunk-1:01")
        self.assertNotEqual(first[0], other_source[0])
        self.assertEqual(first[1], "source_local")

    def test_entity_id_does_not_fall_back_to_normalized_name(self):
        with self.assertRaisesRegex(ValueError, "source_scope_key"):
            canonical_id("Ingredient")

    def test_official_id_cannot_be_used_as_source_scoped_identity(self):
        with self.assertRaisesRegex(TypeError, "official_id"):
            canonical_id("Product", official_id="R-1")

    def test_scope_key_is_not_double_encoded(self):
        eid, _ = canonical_id("Case", source_scope_key=source_scope_key("doc", "doc:PG001:S0001", "case"))
        self.assertNotIn("%25", eid)
        self.assertIn("%3A", eid)


class TestGlobalIds(unittest.TestCase):
    def test_global_id_only_for_allowed_types(self):
        self.assertEqual(global_id("ViolationType", "5-아"), ("violationtype:5-아", "official"))
        for etype in ("AdvertisementClaim", "Case", "EnforcementAction"):
            with self.assertRaises(ValueError):
                global_id(etype, "x")
        with self.assertRaises(ValueError):
            global_id("Product", " ")

    def test_violation_type_key_is_code_regardless_of_source(self):
        a = L.violation_entity("5-아", _src("doc-a", "doc-a:c1"), "q")
        b = L.violation_entity("5-아", _src("doc-b", "doc-b:c9"), "q")
        self.assertEqual(a["entity_id"], b["entity_id"])
        self.assertEqual(a["entity_id"], "violationtype:5-아")
        self.assertEqual(a["attributes"]["identity_scope"], "official")

    def test_violation_codes_share_law_item_provision(self):
        # R2: 코드 앞 숫자 = 법 제8조제1항 호. 별표1 목(나/아)은 법 조항의 목이 아니다.
        _, p1, r1 = L.violation_with_provision("5-나", _src(), "q")
        _, p2, _ = L.violation_with_provision("5-아", _src("doc-b", "doc-b:c2"), "q")
        _, p3, _ = L.violation_with_provision("법8-1-10", _src(), "q")
        self.assertEqual(p1["entity_id"], p2["entity_id"])
        self.assertEqual(p1["entity_id"], "legalprovision:식품 등의 표시·광고에 관한 법률|8||1|5|")
        self.assertEqual(p3["entity_id"], "legalprovision:식품 등의 표시·광고에 관한 법률|8||1|10|")
        self.assertEqual(r1["predicate"], "DEFINED_BY")
        self.assertIsNone(violation_code_to_citation("5-아")["subitem"])

    def test_same_citation_in_different_chunks_is_one_provision(self):
        cit = {"law_name": "식품위생법", "article": 7, "paragraph": 4}
        a = L.provision_entity(cit, _src("d1", "d1:c1"), "q", from_citation=True)
        b = L.provision_entity(cit, _src("d2", "d2:c7"), "q", from_citation=True)
        self.assertEqual(a["entity_id"], b["entity_id"])
        self.assertEqual(a["attributes"]["identity_scope"], "official")

    def test_unknown_law_citation_stays_source_scoped(self):
        cit = {"law_name": "동법", "article": 7}
        a = L.provision_entity(cit, _src("d1", "d1:c1"), "q", from_citation=True)
        b = L.provision_entity(cit, _src("d2", "d2:c7"), "q", from_citation=True)
        self.assertNotEqual(a["entity_id"], b["entity_id"])
        self.assertEqual(a["attributes"]["identity_scope"], "source_local")
        self.assertEqual(a["attributes"]["law_name_raw"], "동법")


class TestLawNameResolution(unittest.TestCase):
    def test_resolves_aliases_and_middot_variants(self):
        canonical = "식품 등의 표시·광고에 관한 법률"
        for raw in ("식품표시광고법", "식품 등의 표시ㆍ광고에 관한 법률", "식품등의표시광고에관한법률"):
            self.assertEqual(resolve_law_name(raw), canonical)
        self.assertEqual(resolve_law_name("건강기능식품법"), "건강기능식품에 관한 법률")
        self.assertEqual(resolve_law_name("축산물 위생관리법 시행령"), "축산물 위생관리법 시행령")

    def test_strips_leading_sentence_noise(self):
        self.assertEqual(resolve_law_name("영업 폐업할 경우 폐업신고를 이행하지 않았으므로 식품위생법"), "식품위생법")
        self.assertEqual(resolve_law_name("처분대상자는 건강기능식품판매업에 대하여 건강기능식품법"), "건강기능식품에 관한 법률")

    def test_referents_are_unresolved(self):
        for raw in ("법", "동법", "같은 법", "조 또는 법", "호 및 동법", "폐업하고자 할 때 같은법", None, ""):
            self.assertIsNone(resolve_law_name(raw), raw)

    def test_provision_key_requires_law(self):
        self.assertIsNone(provision_key({"law_name": None, "article": 8}))
        self.assertEqual(provision_key({"law_name": "식품위생법", "article": 7, "article_sub": 2}), "식품위생법|7|2|||")


class TestRecordIds(unittest.TestCase):
    def test_recognition_number_variants(self):
        for raw in ("제2023-40호", "2023-40", "기능성원료인정제2023-040호"):
            self.assertEqual(normalize_recognition_no(raw), "2023-40")
        self.assertIsNone(normalize_recognition_no(""))

    def _product_chunk(self, doc, report="2022051450995", lcns="20220514509"):
        fields = {"PRDLST_REPORT_NO": report, "PRDLST_NM": "테스트제품", "LCNS_NO": lcns,
                  "BSSH_NM": "테스트식품", "RAWMTRL_NM": "정제수, 설탕"}
        return {"document_id": doc, "chunk_id": f"{doc}:PRODUCT:{report}", "chunk_type": "record",
                "original_fields": fields}

    def test_product_and_company_merge_across_documents(self):
        a = SM.extract(self._product_chunk("DOC-A"))
        b = SM.extract(self._product_chunk("DOC-B"))
        ids = lambda r, t: [e["entity_id"] for e in r["entities"] if e["entity_type"] == t]
        self.assertEqual(ids(a, "Product"), ["product:2022051450995"])
        self.assertEqual(ids(a, "Product"), ids(b, "Product"))
        self.assertEqual(ids(a, "Company"), ["company:20220514509"])
        self.assertEqual(ids(a, "Company"), ids(b, "Company"))
        # 원재료 언급은 공식 ID가 없으므로 문서별로 남는다
        self.assertNotEqual(ids(a, "Ingredient"), ids(b, "Ingredient"))

    def test_relationship_ids_unique_per_record(self):
        rec = SM.extract(self._product_chunk("DOC-A"))
        rel_ids = [r["relationship_id"] for r in rec["relationships"]]
        self.assertEqual(len(rel_ids), len(set(rel_ids)))

    def test_functional_ingredient_keyed_by_recognition_number(self):
        def chunk(doc, raw_no, name):
            return {"document_id": doc, "chunk_id": f"{doc}:R1", "chunk_type": "record",
                    "original_fields": {"HF_FNCLTY_MTRAL_RCOGN_NO": raw_no, "RAWMTRL_NM": name,
                                        "PRIMARY_FNCLTY": "체지방 감소에 도움"}}
        a = SM.extract(chunk("DOC-A", "제2013-5호", "핑거루트추출분말(판두라틴)"))
        b = SM.extract(chunk("DOC-B", "기능성원료인정제2013-5호", "핑거루트추출물(판두라틴)"))
        self.assertEqual([e["entity_id"] for e in a["entities"]], [e["entity_id"] for e in b["entities"]])
        self.assertEqual(a["entities"][0]["entity_id"], "ingredient:인정:2013-5")


if __name__ == "__main__":
    unittest.main()
