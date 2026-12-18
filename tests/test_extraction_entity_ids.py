import unittest

from src.data_extraction import legal_parser as L
from src.data_extraction import provision_index as PI
from src.data_extraction import structured_mapper as SM
from src.data_extraction import normalization as N
from src.data_extraction.normalization import (
    canonical_id,
    citation_key,
    global_id,
    normalize_recognition_no,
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

    def test_violation_codes_link_to_current_law_item_chunk(self):
        # R2: 코드 앞 숫자 = 법 제8조제1항 호. 별표1 목(나/아)은 법 조항의 목이 아니다.
        # 스키마 v1.1: LegalProvision 키 = provision_id(document_id:chunk_id) → 식품표시광고법 원문 청크.
        _, p1, r1 = L.violation_with_provision("5-나", _src(), "q")
        _, p2, _ = L.violation_with_provision("5-아", _src("doc-b", "doc-b:c2"), "q")
        _, p3, _ = L.violation_with_provision("법8-1-10", _src(), "q")
        self.assertEqual(p1["entity_id"], p2["entity_id"])
        self.assertEqual(p1["entity_id"], "legalprovision:91ecaf0c8f7a4dda:A008:P001:I005")
        self.assertEqual(p1["official_id"], "91ecaf0c8f7a4dda:A008:P001:I005")
        self.assertEqual(p1["attributes"]["citation_key"], "식품 등의 표시·광고에 관한 법률|8||1|5|")
        self.assertEqual(p3["entity_id"], "legalprovision:91ecaf0c8f7a4dda:A008:P001:I010")
        self.assertEqual(r1["predicate"], "DEFINED_BY")
        self.assertIsNone(violation_code_to_citation("5-아")["subitem"])

    def test_law_chunk_and_citation_produce_same_provision_node(self):
        chunk = {"document_id": "91ecaf0c8f7a4dda", "chunk_id": "91ecaf0c8f7a4dda:A008:P001:I005",
                 "chunk_type": "item", "text": "5. 질병의 예방·치료에 효능이 있는 것으로 인식할 우려가 있는 표시 또는 광고",
                 "article": 8, "paragraph": 1, "item": 5, "subitem": None}
        rec = L.from_law_chunk(chunk)
        prov = next(e for e in rec["entities"] if e["entity_type"] == "LegalProvision")
        _, cited, _ = L.violation_with_provision("5-아", _src(), "q")
        self.assertEqual(prov["entity_id"], cited["entity_id"])
        part_of = rec["relationships"][0]
        self.assertEqual((part_of["predicate"], part_of["object_id"]), ("PART_OF", "legaldocument:91ecaf0c8f7a4dda"))

    def test_versions_are_separate_provision_nodes(self):
        # 같은 고시 제2조라도 버전(문서)마다 다른 노드. 인용은 현행(현재 폴더·최신 고시번호) 버전으로 해석.
        key = "식품등의 부당한 표시 또는 광고의 내용 기준|2||||"
        candidates = PI.load()["provisions"][key]
        self.assertGreater(len({c["document_id"] for c in candidates}), 1)
        # 제2025-79호(현행). 같은 판 PDF 사본 cbfc8683ba236d34 는 중복 제거됨 → 법령 API 판
        self.assertEqual(PI.resolve(key)["document_id"], "bc579008458506dd")

    def test_citation_outside_corpus_creates_no_provision(self):
        prov, res = L.cited_provision_entity({"law_name": "위생용품 관리법", "article": 36}, _src(), "q")
        self.assertIsNone(prov)
        self.assertEqual(res["resolution"], "not_in_corpus")
        self.assertEqual(res["citation_key"], "위생용품 관리법|36||||")

    def test_unresolvable_law_name_creates_no_provision(self):
        prov, res = L.cited_provision_entity({"law_name": "동법", "article": 7}, _src(), "q")
        self.assertIsNone(prov)
        self.assertEqual(res["resolution"], "law_unresolved")
        self.assertEqual(L.citation_ref(res), "동법 제7조")

    def test_enforcement_keeps_unresolved_citations_as_attributes(self):
        chunk = {"document_id": "e25157ee2a78cbf1", "chunk_id": "e25157ee2a78cbf1:R1", "chunk_type": "record",
                 "original_fields": {"DSPSDTLS_SEQ": "1", "DSPS_TYPECD_NM": "영업정지", "BSSH_NM": "테스트식당",
                                     "LCNS_NO": "123", "LAWORD_CD_NM": "위생용품 관리법 제36조, 건강기능식품에 관한 법률 제18조"}}
        rec = SM.extract(chunk)
        ea = next(e for e in rec["entities"] if e["entity_type"] == "EnforcementAction")
        a = ea["attributes"]
        status = dict(zip(a["cited_provision_refs"].split(L.CITATION_SEP),
                          a["cited_provision_resolutions"].split(L.CITATION_SEP)))
        self.assertEqual(status, {"위생용품 관리법|36||||": "not_in_corpus", "건강기능식품에 관한 법률|18||||": "resolved"})
        provs = [e["entity_id"] for e in rec["entities"] if e["entity_type"] == "LegalProvision"]
        self.assertEqual(provs, ["legalprovision:0265d6e9e6e846f8:A018"])
        grounded = [r for r in rec["relationships"] if r["predicate"] == "GROUNDED_IN"]
        self.assertEqual([r["object_id"] for r in grounded], provs)


class TestCitationContext(unittest.TestCase):
    def _enforcement(self, laword, viltcn):
        chunk = {"document_id": "e25157ee2a78cbf1", "chunk_id": "e25157ee2a78cbf1:T1", "chunk_type": "record",
                 "original_fields": {"DSPSDTLS_SEQ": "1", "DSPS_TYPECD_NM": "영업정지", "BSSH_NM": "테스트",
                                     "LCNS_NO": "1", "LAWORD_CD_NM": laword, "VILTCN": viltcn}}
        rec = SM.extract(chunk)
        return rec, rec["entities"][0]["attributes"]

    def test_referent_inherits_previous_law(self):
        rec, a = self._enforcement("식품 등의 표시·광고에 관한 법률 제8조 1항",
                                   "법 제4조 제1항 제5호를 위반하여 표시")
        refs = a["cited_provision_refs"].split(L.CITATION_SEP)
        sources = a["cited_provision_law_sources"].split(L.CITATION_SEP)
        self.assertIn("식품 등의 표시·광고에 관한 법률|4||1|5|", refs)
        self.assertEqual(sources[refs.index("식품 등의 표시·광고에 관한 법률|4||1|5|")], "inherited")
        self.assertNotIn("law_unresolved", a["cited_provision_resolutions"])

    def test_referent_after_decree_points_to_parent_act(self):
        res = L.resolve_citations([
            {"law_name": "건강기능식품에 관한 법률 시행규칙", "article": 2},
            {"law_name": "법", "article": 18},
        ])
        self.assertEqual(res[1]["law_name"], "건강기능식품에 관한 법률")
        self.assertEqual(res[1]["law_source"], "inherited")
        self.assertEqual(res[1]["provision_id"], "0265d6e9e6e846f8:A018")

    def test_referent_without_context_stays_unresolved(self):
        res = L.resolve_citations([{"law_name": "동법", "article": 7}])
        self.assertEqual(res[0]["resolution"], "law_unresolved")

    def test_non_referent_word_ending_in_beop_is_not_inherited(self):
        self.assertFalse(N.is_law_referent("표시 방법"))
        self.assertTrue(N.is_law_referent("폐업하고자 할 때 같은 법"))
        self.assertTrue(N.is_law_referent("호 및 동법"))

    def test_parent_fallback_when_unit_chunk_missing(self):
        # 식품표시광고법 제4조제1항제3호 하목 청크는 없다 → 상위 조항 청크에 연결(목은 번호로 키를 만든다: 하=14)
        res = L.resolve_citation({"law_name": "식품 등의 표시·광고에 관한 법률", "article": 4,
                                  "paragraph": 1, "item": 3, "subitem": "하"})  # 3호에 하목은 없다
        self.assertEqual(res["resolution"], "resolved_parent")
        self.assertEqual(res["citation_key"], "식품 등의 표시·광고에 관한 법률|4||1|3|14")
        self.assertTrue(res["provision_id"].startswith("91ecaf0c8f7a4dda:A004"))  # 현행 판(법률 제21707호) 우선
        prov = L.provision_entity_for(res, _src(), "q")
        self.assertIsNone(prov["attributes"].get("subitem"))
        self.assertEqual(prov["attributes"]["citation_key"], res["matched_key"])

    def test_ad_related_by_law_then_keyword(self):
        _, a = self._enforcement("식품 등의 표시·광고에 관한 법률 제8조 1항", "부당광고")
        self.assertEqual((a["ad_related"], a["ad_related_basis"]), (True, "law:식품 등의 표시·광고에 관한 법률"))
        _, a = self._enforcement("식품위생법 제44조 1항", "유통기한 경과 제품 판매 목적 보관, 허위 표시")
        self.assertEqual((a["ad_related"], a["ad_related_basis"]), (True, "keyword:허위"))
        _, a = self._enforcement("식품위생법 제36조(시설기준)", "시설물 무단멸실")
        self.assertEqual((a["ad_related"], a["ad_related_basis"]), (False, "none"))


class TestEnforcementViolationChain(unittest.TestCase):
    VILTCN = ("(20260414)○「식품 등의 표시·광고에 관한 법률」제8조제1항제3호에 따라 누구든지 … 아니 되나, "
              "- 상기 영업자는 ’AMAN 천연벌꿀 250g’ 제품에 대해 인터넷 판매사이트에서   ’면역력 강화, 피로회복 ’ 등을 "
              "표시 하여 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 광고를 한 사실이 있음")

    def test_viltcn_claims_skip_product_name(self):
        self.assertEqual(SM.viltcn_claims(self.VILTCN), ["면역력 강화", "피로회복"])

    def test_code_only_when_law_item_has_single_code(self):
        self.assertEqual(L.violation_code_for_law_item(3)["violation_code"], "3")
        self.assertEqual(L.violation_code_for_law_item(10)["violation_code"], "법8-1-10")
        for item in (1, 2, 4, 5, 7, None):  # 별표1 목으로 나뉘는 호는 조항만으로 코드를 정하지 않는다
            self.assertIsNone(L.violation_code_for_law_item(item), item)

    def test_enforcement_record_links_claim_to_code_and_provision(self):
        chunk = {"document_id": "e25157ee2a78cbf1", "chunk_id": "e25157ee2a78cbf1:T2", "chunk_type": "case",
                 "original_fields": {"DSPSDTLS_SEQ": "9", "DSPS_TYPECD_NM": "과징금", "LCNS_NO": "1",
                                     "PRCSCITYPOINT_BSSHNM": "테스트(주)", "VILTCN": self.VILTCN,
                                     "LAWORD_CD_NM": "식품 등의 표시·광고에 관한 법률 제8조(부당한 표시 또는 광고행위의 금지) 1항"}}
        rec = SM.extract(chunk)
        by_type = {}
        for e in rec["entities"]:
            by_type.setdefault(e["entity_type"], []).append(e)
        self.assertEqual([e["mention"] for e in by_type["AdvertisementClaim"]], ["면역력 강화", "피로회복"])
        self.assertEqual(by_type["ViolationType"][0]["entity_id"], "violationtype:3")
        self.assertIn("rule_version", by_type["ViolationType"][0]["attributes"])
        preds = [(r["predicate"], r["object_id"]) for r in rec["relationships"]]
        self.assertIn(("DEFINED_BY", "legalprovision:91ecaf0c8f7a4dda:A008:P001:I003"), preds)
        self.assertEqual(sum(1 for p, o in preds if p == "INDICATES_RISK_OF" and o == "violationtype:3"), 2)

    def test_item_candidate_when_mok_is_unspecified(self):
        chunk = {"document_id": "e25157ee2a78cbf1", "chunk_id": "e25157ee2a78cbf1:T3", "chunk_type": "case",
                 "original_fields": {"DSPSDTLS_SEQ": "10", "LCNS_NO": "1", "LAWORD_CD_NM": "",
                                     "VILTCN": "「식품 등의 표시·광고에 관한 법률」제8조제1항제1호 위반, ’당뇨 치료’ 등의 광고"}}
        rec = SM.extract(chunk)
        types = {e["entity_type"] for e in rec["entities"]}
        self.assertIn("AdvertisementClaim", types)
        self.assertIn("ViolationType", types)
        vt = next(e for e in rec["entities"] if e["entity_type"] == "ViolationType")
        self.assertEqual(vt["official_id"], "법8-1-1")
        risk = next(r for r in rec["relationships"] if r["predicate"] == "INDICATES_RISK_OF")
        self.assertEqual(risk["relationship_status"], "system_candidate")
        self.assertEqual(risk["review_status"], "pending")


class TestLawNameResolution(unittest.TestCase):
    def test_resolves_aliases_and_middot_variants(self):
        canonical = "식품 등의 표시·광고에 관한 법률"
        for raw in ("식품표시광고법", "식품 등의 표시ㆍ광고에 관한 법률", "식품등의표시광고에관한법률",
                    "식품 등의 표시\u2024광고에 관한 법률", "식품 등의 표시 및 광고에 관한 법률"):
            self.assertEqual(resolve_law_name(raw), canonical)
        self.assertEqual(resolve_law_name("건강기능식품법"), "건강기능식품에 관한 법률")
        self.assertEqual(resolve_law_name("축산물 위생관리법 시행령"), "축산물 위생관리법 시행령")

    def test_strips_leading_sentence_noise(self):
        self.assertEqual(resolve_law_name("영업 폐업할 경우 폐업신고를 이행하지 않았으므로 식품위생법"), "식품위생법")
        self.assertEqual(resolve_law_name("처분대상자는 건강기능식품판매업에 대하여 건강기능식품법"), "건강기능식품에 관한 법률")

    def test_referents_are_unresolved(self):
        for raw in ("법", "동법", "같은 법", "조 또는 법", "호 및 동법", "폐업하고자 할 때 같은법", None, ""):
            self.assertIsNone(resolve_law_name(raw), raw)

    def test_citation_key_requires_law(self):
        self.assertIsNone(citation_key({"law_name": None, "article": 8}))
        self.assertEqual(citation_key({"law_name": "식품위생법", "article": 7, "article_sub": 2}), "식품위생법|7|2|||")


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
        ing = lambda r: next(e for e in r["entities"] if e["entity_type"] == "Ingredient")
        fc = lambda r: next(e for e in r["entities"] if e["entity_type"] == "FunctionalClaim")
        self.assertEqual(ing(a)["entity_id"], ing(b)["entity_id"])
        self.assertEqual(ing(a)["entity_id"], "ingredient:인정:2013-5")
        # 스키마 v1.1: FunctionalClaim 인정번호 단독키 금지 → 문서별 노드, 인정번호는 속성으로만
        self.assertNotEqual(fc(a)["entity_id"], fc(b)["entity_id"])
        self.assertEqual(fc(a)["attributes"]["recognition_no"], "2013-5")
        with self.assertRaises(ValueError):
            global_id("FunctionalClaim", "인정:2013-5")


if __name__ == "__main__":
    unittest.main()


class TestFunctionalClaimFields(unittest.TestCase):
    """기능성원료 두 자료의 필드 이름이 다르다: 개별인정(RAWMTRL_NM·PRIMARY_FNCLTY) / 인정현황(APLC_RAWMTRL_NM·FNCLTY_CN)."""

    def _claims(self, fields):
        chunk = {"document_id": "389128677e1eb090", "chunk_id": "389128677e1eb090:R000001", "chunk_type": "record",
                 "original_fields": fields}
        rec = SM.extract(chunk)
        return {e["entity_type"]: e for e in rec["entities"]}

    def test_recognition_status_dataset_fields(self):
        ents = self._claims({"HF_FNCLTY_MTRAL_RCOGN_NO": "2006-11", "APLC_RAWMTRL_NM": "식물스타놀에스테르",
                             "FNCLTY_CN": "“혈중 콜레스테롤 수치 개선에 도움을 줄 수 있습니다”"})
        self.assertEqual(ents["Ingredient"]["mention"], "식물스타놀에스테르")
        self.assertEqual(ents["FunctionalClaim"]["mention"], "혈중 콜레스테롤 수치 개선에 도움을 줄 수 있습니다")

    def test_individual_recognition_keeps_korean_part(self):
        ents = self._claims({"HF_FNCLTY_MTRAL_RCOGN_NO": "2023-40", "RAWMTRL_NM": "두충우슬추출복합물",
                             "PRIMARY_FNCLTY": "(국문) 갱년기 남성의 건강에 도움을 줄 수 있음\n(영문) May help"})
        self.assertEqual(ents["FunctionalClaim"]["mention"], "갱년기 남성의 건강에 도움을 줄 수 있음")
        self.assertIn("(영문)", ents["FunctionalClaim"]["attributes"]["fnclty_raw"])
