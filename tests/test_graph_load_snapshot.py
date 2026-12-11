"""반복 적재 검증 결과의 비교 규칙."""

from scripts.graph_load_snapshot import EXPECTED_PAIRS, compare_snapshots, collect_snapshot


class FakeSession:
    def run(self, query):
        if "WHERE NOT (n)--()" in query:
            return [{"l": "Document", "n": 1}]
        if "AS missing" in query:
            return [{"missing": 0}]
        if "WHERE NOT (:Document)-[:HAS_CHUNK]" in query:
            return [{"n": 0}]
        if "OPTIONAL MATCH (c:Chunk" in query:
            return [{"n": 0}]
        if "UNWIND labels(n)" in query:
            return [{"l": "Document", "n": 2}, {"l": "ViolationType", "n": 26}]
        if "type(r) AS t" in query and "RETURN type(r)" in query:
            return [{"t": "DEFINED_BY", "n": 26}]
        if "WITH v.code AS c" in query:
            return []
        if "WITH a, b, type(r)" in query:
            return []
        if "count(DISTINCT [origin" in query:
            return [{"n": 32}]
        if "in_backend_codes" in query:
            return [{"n": 0}]
        if "MATCH (d:LegalDocument)" in query:
            return [{"n": 0}]
        if "source_chunk_id" in query:
            return [{"n": 0}]
        if "count(DISTINCT v)" in query:
            return [{"types": 26, "links": 26}]
        if "MATCH (e:Evidence)" in query:
            return [{"n": 0}]
        raise AssertionError(query)


def test_collect_snapshot_reads_actual_database_counts():
    snapshot = collect_snapshot(FakeSession())
    assert snapshot == {
        "nodes_by_label": {"Document": 2, "ViolationType": 26},
        "relationships_by_type": {"DEFINED_BY": 26},
        "violation_type_duplicate_keys": [],
        "duplicate_relationship_pairs": [],
        "provision_source_mismatches": 0,
        "legal_document_source_mismatches": 0,
        "seed_violation_type_overwrites": 0,
        "defined_by": {"types": 26, "links": 26},
        "paired_provisions": 32,
        "untraced_evidence": 0,
        "required_key_missing_by_label": {label: 0 for label in __import__("src.graph_loading.extraction_loader", fromlist=["LABEL_KEYS"]).LABEL_KEYS},
        "orphan_nodes_by_label": {"Document": 1},
        "chunk_without_document": 0,
        "provision_without_chunk": 0,
    }


def test_compare_reports_changed_counts_and_zero_checks():
    before = collect_snapshot(FakeSession())
    after = {**before, "relationships_by_type": {"DEFINED_BY": 27},
             "untraced_evidence": 1}
    problems = compare_snapshots(before, after)
    assert any("DEFINED_BY" in problem and "26" in problem and "27" in problem
               for problem in problems)
    assert any("untraced_evidence" in problem for problem in problems)


def test_compare_rejects_two_identical_bad_snapshots():
    bad = {**collect_snapshot(FakeSession()), "paired_provisions": 25}
    assert any("32" in problem and "25" in problem
               for problem in compare_snapshots(bad, bad))


def test_compare_pins_expected_pairs_by_default():
    assert EXPECTED_PAIRS == 32
    old = {**collect_snapshot(FakeSession()), "paired_provisions": 26}
    assert any("기대 32" in p and "26" in p for p in compare_snapshots(old, old))


def test_compare_can_skip_exact_pair_check():
    snapshot = {**collect_snapshot(FakeSession()), "paired_provisions": 40}
    assert compare_snapshots(snapshot, snapshot, expected_pairs=None) == []


def test_compare_reports_pair_count_change_between_snapshots():
    before = collect_snapshot(FakeSession())
    after = {**before, "paired_provisions": 26}
    assert any("paired_provisions" in p and "26" in p and "32" in p
               for p in compare_snapshots(before, after, expected_pairs=None))


def test_compare_rejects_zero_pairs_without_expected_value():
    bad = {**collect_snapshot(FakeSession()), "paired_provisions": 0}
    assert any("1쌍 이상" in p for p in compare_snapshots(bad, bad, expected_pairs=None))


def test_compare_allows_total_defined_by_above_paired_provision_count():
    snapshot = {**collect_snapshot(FakeSession()), "defined_by": {"types": 29, "links": 52}}
    assert compare_snapshots(snapshot, snapshot) == []


def test_compare_flags_seed_violation_type_overwritten_by_loader():
    bad = {**collect_snapshot(FakeSession()), "seed_violation_type_overwrites": 2}
    assert any("seed_violation_type_overwrites" in problem for problem in compare_snapshots(bad, bad))


def test_compare_rejects_missing_required_key_even_when_unchanged():
    good = collect_snapshot(FakeSession())
    bad = {**good, "required_key_missing_by_label": {**good["required_key_missing_by_label"], "Product": 1}}
    assert any("required_key_missing_by_label.Product" in p for p in compare_snapshots(bad, bad))


def test_compare_reports_orphan_delta():
    good = collect_snapshot(FakeSession())
    bad = {**good, "orphan_nodes_by_label": {"Document": 2}}
    assert any("orphan_nodes_by_label.Document" in p for p in compare_snapshots(good, bad))
