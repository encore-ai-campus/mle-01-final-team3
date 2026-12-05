"""전수 적재 로더: 개체·관계 → 라벨·키·상태, 근거 모드, 배치 쓰기(가짜 세션)."""
import json

import pytest

from src.graph_loading import extraction_loader as EL
from src.graph_loading.reject_policy import build_manifest

SRC = {"document_id": "e25157ee2a78cbf1", "chunk_id": "e25157ee2a78cbf1:R1", "chunk_type": "case",
       "source_path": "x.json", "source_page": None, "source_span": "record 1"}


def ev(quote="q", etype="direct_text"):
    return [{"source": SRC, "quote": quote, "evidence_type": etype, "supports": "relationship"}]


def ent(eid, etype, official=None, **attrs):
    return {"entity_id": eid, "entity_type": etype, "mention": eid.split(":")[-1], "normalized_value": None,
            "official_id": official, "attributes": attrs, "extraction_status": "source_confirmed",
            "review_status": "not_reviewed", "evidence": ev()}


def rel(rid, s, p, o, status="source_confirmed", etype="direct_text"):
    return {"relationship_id": rid, "subject_id": s, "predicate": p, "object_id": o,
            "relationship_status": status, "evidence_type": etype, "extraction_method": "rule_mapping",
            "review_status": "not_reviewed", "evidence": ev(etype=etype)}


RECORD = {
    "source": SRC,
    "entities": [
        ent("enforcementaction:x", "EnforcementAction", "9"),
        ent("company:123", "Company", "123", identity_scope="official"),
        ent("legalprovision:7d:A008", "LegalProvision", "7d:A008", provision_id="7d:A008"),
        ent("violationtype:3", "ViolationType", "3", rule_version="시행령 별표1(2023-12-26)"),
        ent("ingredient:p!c!ingredient:01", "Ingredient", None, identity_scope="source_local"),
        ent("ingredient:인정:2023-40", "Ingredient", "인정:2023-40", identity_scope="official"),
        ent("reviewdecision:1", "ReviewDecision", "1"),
        ent("advertisementclaim:c1", "AdvertisementClaim"),
        ent("product:p1", "Product", "p1"),
    ],
    "relationships": [
        rel("r1", "enforcementaction:x", "ISSUED_FOR", "company:123", etype="structured_field"),
        rel("r2", "enforcementaction:x", "GROUNDED_IN", "legalprovision:7d:A008"),
        rel("r3", "advertisementclaim:c1", "INDICATES_RISK_OF", "violationtype:3", status="unresolved"),
        rel("r4", "company:123", "MANUFACTURES", "product:p1", status="system_candidate"),
        rel("r5", "company:123", "HAS_CLAIM", "reviewdecision:1"),           # 백엔드 소유 끝점 → 건너뜀
        rel("r6", "product:p1", "CONTAINS", "ingredient:p!c!ingredient:01", etype="structured_field"),
    ],
}


def by_label(nodes):
    out = {}
    for n in nodes:
        out.setdefault(n["label"], []).append(n)
    return out


def test_labels_and_keys_follow_schema():
    nodes, _, stats = EL.record_rows(RECORD)
    labels = by_label(nodes)
    assert labels["LegalProvision"][0]["key"] == {"provision_id": "7d:A008"}
    assert labels["ViolationType"][0]["key"] == {"code": "3", "rule_version": "시행령 별표1(2023-12-26)"}
    assert labels["Company"][0]["key"] == {"company_id": "company:123"}
    assert labels["Company"][0]["props"]["license_no"] == "123"
    assert labels["ProductIngredient"][0]["key"] == {"ingredient_occurrence_id": "ingredient:p!c!ingredient:01"}
    assert labels["Ingredient"][0]["key"] == {"ingredient_id": "ingredient:인정:2023-40"}
    assert "ReviewDecision" not in labels and stats["skipped_entity:ReviewDecision"] == 1
    assert labels["Chunk"][0]["key"] == {"chunk_id": SRC["chunk_id"]}


def test_cited_provision_keeps_its_own_chunk_and_does_not_overwrite():
    # 처분 레코드(R1)가 인용한 조항: 출처는 조항 자신의 청크, 기존 노드 속성은 덮어쓰지 않음
    nodes, _, _ = EL.record_rows(RECORD)
    cited = by_label(nodes)["LegalProvision"][0]
    assert cited["props"]["source_chunk_id"] == "7d:A008"
    assert cited["props"]["source_document_id"] == "7d"
    assert cited["own"] is False
    # 조항 자신의 청크에서 나온 행은 덮어쓴다
    own_src = dict(SRC, document_id="7d", chunk_id="7d:A008")
    own_nodes, _, _ = EL.record_rows({"source": own_src, "entities": [RECORD["entities"][2]], "relationships": []})
    assert by_label(own_nodes)["LegalProvision"][0]["own"] is True
    q = EL.node_query("LegalProvision")
    assert "ON CREATE SET n += row.props" in q and "coalesce(row.own, true)" in q


def test_cited_legal_document_does_not_overwrite_own_document():
    key = {"source_id": "law-document"}
    assert EL.is_own_source("LegalDocument", key,
                            {"document_id": "law-document", "chunk_id": "law-document:A001"})
    assert not EL.is_own_source("LegalDocument", key,
                                {"document_id": "citing-document", "chunk_id": "citing-document:1"})


def test_cited_violation_type_never_overwrites_seed_node():
    # 위반 유형 노드의 주인은 시드다. 추출 레코드는 처음 만들 때만 속성을 쓴다
    nodes, _, _ = EL.record_rows(RECORD)
    assert by_label(nodes)["ViolationType"][0]["own"] is False
    assert not EL.is_own_source("ViolationType", {"code": "3", "rule_version": "v"},
                                {"document_id": "426e03491e10c123", "chunk_id": "426e03491e10c123:B001:R012"})


def test_status_mapping_and_unverified_has_no_domain_edge():
    _, rels, stats = EL.record_rows(RECORD)
    domain = {r["type"]: r for r in rels if r["type"] not in ("ASSERTS", "OBJECT", "CITES", "HAS_CHUNK")}
    assert domain["ISSUED_FOR"]["props"]["status"] == "CONFIRMED"
    assert domain["MANUFACTURES"]["props"]["status"] == "CANDIDATE"
    assert "INDICATES_RISK_OF" not in domain                 # UNVERIFIED → 근거만
    assert stats["unverified_kept_as_evidence"] == 1 and stats["dangling_relationship"] == 1
    ev_objects = [r for r in rels if r["type"] == "OBJECT"]
    assert any(r["to"][0] == "ViolationType" for r in ev_objects)   # UNVERIFIED 도 Evidence 로 남는다


def test_evidence_modes():
    def count(mode):
        nodes, _, _ = EL.record_rows(RECORD, evidence_mode=mode)
        return sum(1 for n in nodes if n["label"] == "Evidence")
    assert count("all") == 5                 # r1~r4, r6 (r5 는 끝점 없음)
    assert count("text") == 3                # r1·r6(structured_field) 제외
    assert count("none") == 1                # UNVERIFIED 는 근거로만 남으므로 항상


def test_include_exclude_labels():
    nodes, rels, stats = EL.record_rows(RECORD, exclude={"Company"})
    assert "Company" not in by_label(nodes) and stats["filtered_entity:Company"] == 1
    assert not any(r["type"] == "ISSUED_FOR" for r in rels)


def test_queries_use_static_labels_and_keys():
    assert "MERGE (n:ViolationType {code: row.key.code, rule_version: row.key.rule_version})" in EL.node_query("ViolationType")
    q = EL.rel_query("GROUNDED_IN", "EnforcementAction", "LegalProvision")
    assert "MATCH (a:EnforcementAction {enforcement_id: row.from.enforcement_id})" in q
    assert "MERGE (a)-[r:GROUNDED_IN]->(b)" in q
    stmts = EL.schema_statements()
    assert any("FOR (n:ViolationType) REQUIRE (n.code, n.rule_version) IS UNIQUE" in s
               for s in stmts)
    assert any("REQUIRE n.provision_id IS UNIQUE" in s for s in stmts)


def test_rejects_identify_skipped_items_and_original_values():
    rejected = []
    EL.record_rows({**RECORD, "extraction_id": "ex-test"}, reject=rejected.append)
    by_reason = {r["reason"]: r for r in rejected}
    skipped = by_reason["skipped_entity"]
    assert skipped["record_id"] == "ex-test"
    assert skipped["chunk_id"] == SRC["chunk_id"]
    assert skipped["document_id"] == SRC["document_id"]
    assert skipped["item_id"] == "reviewdecision:1"
    assert skipped["raw_value"]["entity_type"] == "ReviewDecision"
    dangling = by_reason["dangling_relationship"]
    assert dangling["item_id"] == "r5"
    assert dangling["raw_value"]["object_id"] == "reviewdecision:1"


def test_failed_batch_is_recorded_and_next_batch_continues():
    class FailingSession:
        def __init__(self):
            self.calls = 0

        def run(self, query, **params):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("database rejected batch")
            return self

        def consume(self):
            return self

    rejected = []
    loader = EL.Loader(FailingSession(), batch_size=1, reject=rejected.append)
    origin = {"record_id": "ex-1", "chunk_id": "d:c", "document_id": "d"}
    loader.add_node({"label": "Company", "key": {"company_id": "c1"},
                     "props": {"entity_id": "c1"}}, origin=origin)
    loader.add_node({"label": "Company", "key": {"company_id": "c2"},
                     "props": {"entity_id": "c2"}}, origin=origin)
    assert loader.written[("node", "Company")] == 1
    assert rejected[0]["reason"] == "write_exception"
    assert rejected[0]["record_id"] == "ex-1"
    assert rejected[0]["item_id"] == "c1"


def test_unmatched_database_relationship_is_rejected():
    class Session:
        def run(self, query, **params):
            class Result:
                def single(self):
                    return {"c": sum(row["from"]["company_id"] == "exists"
                                     for row in params["rows"])}

                def consume(self):
                    pass
            return Result()

    rejected = []
    loader = EL.Loader(Session(), batch_size=2, reject=rejected.append)
    for company in ("exists", "missing"):
        loader.add_rel({"type": "MANUFACTURES", "from": ("Company", {"company_id": company}),
                        "to": ("Product", {"product_id": "p"}),
                        "props": {"relationship_id": f"r-{company}"}},
                       origin={"record_id": "ex-1", "chunk_id": "d:c", "document_id": "d"})
    assert [row["item_id"] for row in rejected] == ["r-missing"]
    assert rejected[0]["reason"] == "missing_db_endpoint"


class FakeSession:
    def __init__(self):
        self.calls = []

    def run(self, query, **params):
        self.calls.append((query, params))
        return self

    def consume(self):
        return None


def test_load_writes_nodes_before_relationships_in_batches(tmp_path):
    path = tmp_path / "x.jsonl"
    path.write_text("\n".join(json.dumps(RECORD, ensure_ascii=False) for _ in range(3)) + "\n", encoding="utf-8")
    session = FakeSession()
    result = EL.load([path], session, batch_size=2)
    kinds = ["MERGE (n:" in q for q, _ in session.calls]
    assert kinds.index(False) > max(i for i, k in enumerate(kinds) if k)   # 모든 노드 쓰기가 관계보다 먼저
    assert all(len(p["rows"]) <= 2 for _, p in session.calls)
    assert result["unique_nodes"]["Document"] == 1                        # 반복 문서 노드는 한 번만
    doc_rows = sum(len(p["rows"]) for q, p in session.calls if "MERGE (n:Document" in q)
    assert doc_rows == 1
    assert result["records"] == 3


def test_bad_input_record_is_rejected_once_and_later_records_load(tmp_path):
    path = tmp_path / "mixed.jsonl"
    path.write_text("{broken\n" + json.dumps({"source": SRC, "entities": [{"entity_type": "Company"}],
                                               "relationships": []}) + "\n"
                    + json.dumps({"source": SRC, "entities": [ent("company:ok", "Company")],
                                  "relationships": []}) + "\n", encoding="utf-8")
    rejected = []
    result = EL.load([path], None, reject=rejected.append)
    assert result["records"] == 1
    assert result["invalid_records"] == 2
    assert [r["reason"] for r in rejected] == ["invalid_json", "invalid_record"]
    assert [r["line"] for r in rejected] == [1, 2]
    assert result["unique_nodes"]["Company"] == 1


def test_missing_provenance_and_bad_evidence_source_are_rejected(tmp_path):
    missing_source = {"source": {}, "entities": [ent("company:no-source", "Company")],
                      "relationships": []}
    bad_evidence = {"source": SRC, "entities": [ent("company:c1", "Company"),
                                                 ent("product:p1", "Product")],
                    "relationships": [dict(rel("r1", "company:c1", "MANUFACTURES", "product:p1"),
                                           evidence=[{"source": "bad"}])]}
    path = tmp_path / "bad-provenance.jsonl"
    path.write_text("\n".join(json.dumps(item, ensure_ascii=False)
                              for item in (missing_source, bad_evidence)) + "\n", encoding="utf-8")
    rejected = []
    result = EL.load([path], None, reject=rejected.append)
    assert result["invalid_records"] == 2
    assert result["records"] == 0
    assert all(row["reason"] == "invalid_record" for row in rejected)


def test_strict_dry_run_exits_nonzero_when_input_is_rejected(tmp_path, monkeypatch, capsys):
    path = tmp_path / "bad.jsonl"
    path.write_text("{broken\n", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["loader", "--input", str(path), "--dry-run",
                                    "--rejects", str(tmp_path / "rejects.jsonl"), "--fail-on-rejects"])
    with pytest.raises(SystemExit) as exc:
        EL.main()
    assert exc.value.code == 2
    assert json.loads(capsys.readouterr().out)["invalid_records"] == 1


def test_reject_policy_allows_known_exclusion_but_fails_new_identity(tmp_path, monkeypatch, capsys):
    record = {"extraction_id": "record-1", "source": SRC,
              "entities": [ent("law:known", "LegalDocument")], "relationships": []}
    known = []
    EL.record_rows(record, reject=known.append)
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps(build_manifest(known, scope="test")), encoding="utf-8")
    input_path = tmp_path / "input.jsonl"
    args = ["loader", "--input", str(input_path), "--dry-run", "--reject-policy", str(policy)]
    input_path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    monkeypatch.setattr("sys.argv", args)
    EL.main()
    assert json.loads(capsys.readouterr().out)["reject_policy"]["unexpected_rejects"] == 0

    record["entities"][0]["entity_id"] = "law:new"
    input_path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        EL.main()
    assert exc.value.code == 2
    assert json.loads(capsys.readouterr().out)["reject_policy"]["unexpected_rejects"] == 1


def test_reject_policy_rejects_changed_input_hash(tmp_path, monkeypatch):
    input_path = tmp_path / "input.jsonl"
    input_path.write_text("{}\n", encoding="utf-8")
    manifest = build_manifest([], scope="test")
    manifest["inputs"] = {str(input_path).replace("\\", "/"): "0" * 64}
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["loader", "--input", str(input_path), "--dry-run",
                                    "--reject-policy", str(policy)])
    with pytest.raises(SystemExit) as exc:
        EL.main()
    assert exc.value.code == 2


def test_aura_requires_confirmation(monkeypatch):
    monkeypatch.setattr("sys.argv", ["x", "--input", "nothing.jsonl", "--target", "aura"])
    with pytest.raises(SystemExit, match="confirm-aura"):
        EL.main()


def test_source_local_ingredient_without_product_row_is_ingredient():
    """식품원료 목록처럼 제품 행이 아닌 출처 범위 원료는 ProductIngredient 가 아니다(고립 노드 원인)."""
    record = {"source": SRC, "entities": [ent("ingredient:d!c!ingredient:01", "Ingredient", None, identity_scope="source_local")],
              "relationships": []}
    nodes, _, _ = EL.record_rows(record)
    assert [n["label"] for n in nodes if n["label"] in ("Ingredient", "ProductIngredient")] == ["Ingredient"]
