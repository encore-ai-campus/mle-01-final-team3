"""고정된 추출 범위에서 검토한 제외 항목만 허용하는 정책."""

from collections import Counter
from hashlib import sha256
import json


def signature(row: dict) -> str:
    """원문 텍스트 없이 제외 항목의 출처·ID·사유를 식별한다."""
    raw = row.get("raw_value")
    entity_type = raw.get("entity_type") if row.get("reason") == "missing_key" and isinstance(raw, dict) else None
    identity = {key: row.get(key) for key in ("reason", "record_id", "chunk_id", "document_id",
                                              "item_type", "item_id")}
    identity["entity_type"] = entity_type
    encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(encoded.encode("utf-8")).hexdigest()


def build_manifest(rows, *, scope: str, decisions: dict | None = None) -> dict:
    """이미 검토한 제외 로그에서 정확한 항목과 최대 허용 횟수를 고정한다."""
    approved = Counter()
    reasons = Counter()
    for row in rows:
        if row.get("reason") not in {"missing_key", "dangling_relationship"}:
            raise ValueError(f"검토되지 않은 제외 사유: {row.get('reason')!r}")
        approved[signature(row)] += 1
        raw = row.get("raw_value")
        detail = raw.get("entity_type") if row["reason"] == "missing_key" and isinstance(raw, dict) else None
        reasons[f"{row['reason']}:{detail}" if detail else row["reason"]] += 1
    return {"version": 1, "scope": scope, "approved": dict(sorted(approved.items())),
            "reason_counts": dict(sorted(reasons.items())), "decisions": decisions or {}}


class RejectPolicy:
    def __init__(self, manifest: dict):
        if manifest.get("version") != 1 or not isinstance(manifest.get("approved"), dict):
            raise ValueError("지원하지 않는 제외 정책 형식")
        self.manifest = manifest
        self.approved = manifest["approved"]
        self.observed = Counter()
        self.accepted = 0
        self.unexpected = 0

    def observe(self, row: dict) -> bool:
        key = signature(row)
        self.observed[key] += 1
        accepted = self.observed[key] <= self.approved.get(key, 0)
        if accepted:
            self.accepted += 1
        else:
            self.unexpected += 1
        return accepted

    def summary(self) -> dict:
        resolved = sum(max(limit - self.observed[key], 0) for key, limit in self.approved.items())
        return {"accepted_rejects": self.accepted, "unexpected_rejects": self.unexpected,
                "resolved_rejects": resolved}
