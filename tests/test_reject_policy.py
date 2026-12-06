"""승인된 제외 항목은 정확한 식별자와 횟수 범위에서만 허용한다."""

from src.graph_loading.reject_policy import RejectPolicy, build_manifest, signature


def item(item_id="law-1"):
    return {"reason": "missing_key", "record_id": "record-1", "chunk_id": "doc:chunk",
            "document_id": "doc", "item_type": "entity", "item_id": item_id,
            "raw_value": {"entity_type": "LegalDocument"}}


def test_policy_accepts_only_existing_item_and_approved_multiplicity():
    manifest = build_manifest([item(), item()], scope="core")
    policy = RejectPolicy(manifest)
    assert policy.observe(item()) is True
    assert policy.observe(item()) is True
    assert policy.observe(item("new-law")) is False
    assert policy.observe(item()) is False
    assert policy.summary() == {"accepted_rejects": 2, "unexpected_rejects": 2,
                                "resolved_rejects": 0}


def test_resolved_reject_is_not_an_error():
    manifest = build_manifest([item(), item()], scope="core")
    policy = RejectPolicy(manifest)
    assert policy.observe(item()) is True
    assert policy.summary() == {"accepted_rejects": 1, "unexpected_rejects": 0,
                                "resolved_rejects": 1}


def test_signature_uses_item_identity_not_just_reason():
    assert signature(item()) != signature(item("different"))
