from scripts.audit_law_review_candidates import SNAPSHOT, audit, ids, normalize_title, usage


def test_evidence_ids_are_counted_by_document_and_ignore_other_text():
    assert set(ids((['law:426e03491e10c123:B001:R003'], ['bad']))) == {'426e03491e10c123'}
    assert normalize_title('식품 등의 표시ㆍ광고에 관한 법률') == normalize_title('식품 등의 표시·광고에 관한 법률')


def test_real_corpus_review_candidates_include_known_temporal_exception_and_missing_annexes():
    result = audit('2026-12-17')
    assert any(p['chunk_id'] == '5840bab5b8cfa0a8:PG050:S0235' for p in result['proviso_candidates'])
    assert all(not annex['direct_chunk_ids'] for annex in result['annex_2025_60'])
    assert result['frequency_sources']['gold_cases'] > 0
    if not SNAPSHOT.exists():
        assert result['frequency_sources']['snapshot_cases'] == 0
        assert all(d['snapshot_case_count'] is None for d in result['documents'])


def test_missing_frequency_source_is_reported_as_unavailable(tmp_path):
    assert usage(tmp_path / 'missing.jsonl', 'snapshot') == (None, 0)
