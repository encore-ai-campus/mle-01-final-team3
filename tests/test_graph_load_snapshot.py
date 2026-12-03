"""반복 적재 검증 결과의 비교 규칙."""

from scripts.graph_load_snapshot import compare_snapshots, collect_snapshot


class FakeSession:
    def run(self, query):
        if "UNWIND labels(n)" in query:
            return [{"l": "Document", "n": 2}, {"l": "ViolationType", "n": 26}]
        if "type(r) AS t" in query and "RETURN type(r)" in query:
            return [{"t": "DEFINED_BY", "n": 26}]
        if "WITH v.code AS c" in query:
            return []
        if "WITH a, b, type(r)" in query:
            return []
        if "count(DISTINCT [origin" in query:
            return [{"n": 26}]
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
        "paired_provisions": 26,
        "untraced_evidence": 0,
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
    assert any("26" in problem and "25" in problem
               for problem in compare_snapshots(bad, bad))


def test_compare_allows_total_defined_by_above_paired_provision_count():
    snapshot = {**collect_snapshot(FakeSession()), "defined_by": {"types": 29, "links": 52}}
    assert compare_snapshots(snapshot, snapshot) == []


def test_compare_flags_seed_violation_type_overwritten_by_loader():
    bad = {**collect_snapshot(FakeSession()), "seed_violation_type_overwrites": 2}
    assert any("seed_violation_type_overwrites" in problem for problem in compare_snapshots(bad, bad))
