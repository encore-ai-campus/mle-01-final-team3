"""문서별 효력 상태(현행·과거·시행예정) 표: data/document_status.csv.

공유 레지스트리(data/document_registry.csv)는 여러 파이프라인이 읽고 add_law_documents 가 쓰므로
열을 늘리지 않고 별도 파일로 둔다(document_id 로 조인).

status
  current         현행
  past            과거(개정·폐지로 대체됨)
  scheduled       시행예정(as_of 기준 아직 시행 전)
  unknown         법령·고시 폴더인데 판단 근거 없음
  not_applicable  해설서·사례집 등 참고자료(효력 개념 없음)

판정 순서(basis 열에 어느 규칙인지 남긴다)
  1. MANUAL_OVERRIDES (사유 기록)
  2. 경로 표식: /과거/ → past, /시행예정/ → scheduled, /현재/ → current
  3. law/ 폴더 원본 JSON 의 법령 API 메타데이터: 현행여부(Y/N), 시행일자(as_of 와 비교)
  4. law/ 폴더인데 메타데이터 없음 → current(추정)
  5. 그 밖의 법령 범위 문서 → unknown, 법령 범위 밖 → not_applicable

시행 기간 검수(data/document_validity_overrides.csv)
  사람이 law.go.kr 원문과 대조해 승인한 시행 기간·검증 여부. build 가 위 판정 뒤에 덮어쓴다.
  validity_verified 는 build 가 자동으로 True 로 만들지 않으므로, 이 파일에 없는 문서는 다시 만들 때 False 다.
  다시 만들어도 검수 결과가 사라지지 않게 하려고 표에 직접 고치지 않고 이 파일에 남긴다.

사용:
  python -m fvsrc.retrieval.document_status build [--as-of 2026-12-01]
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import date
from pathlib import Path

from fvsrc.retrieval.bm25_retriever import ROOT, is_law_chunk

REGISTRY_PATH = ROOT / "data" / "document_registry.csv"
STATUS_PATH = ROOT / "data" / "document_status.csv"
VALIDITY_OVERRIDES_PATH = ROOT / "data" / "document_validity_overrides.csv"
OVERRIDE_FIELDS = ["document_id", "status", "basis", "effective_from", "effective_to", "validity_verified",
                   "superseded_by", "note", "evidence_url"]
TEMPORAL_FIELDS = ["effective_from", "effective_to", "validity_verified"]
FIELDS = ["document_id", "status", "basis", "effective_date", "superseded_by", "as_of", "note", "source_path", *TEMPORAL_FIELDS]
FILTERED_OUT_BY_CURRENT = frozenset({"past", "scheduled"})

# 경로·메타데이터로 판단할 수 없거나 틀리는 문서. 사유를 note 에 남긴다.
MANUAL_OVERRIDES: dict[str, dict] = {
    "e5b90c83fe342dd5": {
        "status": "past", "superseded_by": "bc579008458506dd",
        "note": "「식품등의 부당한 표시 또는 광고의 내용 기준」 제2024-23호. 제2025-79호(2025.12.4.)로 대체",
    },
    "4875117b2d645c67": {
        "status": "current",
        "note": "건강기능식품의 기준 및 규격 일부개정고시 제2026-43호(2026.6.11.). 01_건강기능식품/현재/제2026-43호와 같은 판",
    },
}

_META_KEYS = ("현행여부", "시행일자")


def _find_meta(obj, out: dict, depth: int = 0) -> dict:
    if depth > 4:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in _META_KEYS and isinstance(v, (str, int)):
                out.setdefault(k, str(v))
            else:
                _find_meta(v, out, depth + 1)
    elif isinstance(obj, list) and obj:
        _find_meta(obj[0], out, depth + 1)
    return out


def read_api_meta(source_path: str) -> dict:
    path = ROOT / source_path
    if not path.exists() or path.suffix != ".json":
        return {}
    try:
        with path.open(encoding="utf-8") as fh:
            return _find_meta(json.load(fh), {})
    except (OSError, ValueError):
        return {}


def _fmt(yyyymmdd: str | None) -> str:
    if yyyymmdd:
        value = str(yyyymmdd)
        if len(value) == 8 and value.isdigit():
            value = f"{value[:4]}-{value[4:6]}-{value[6:]}"
        try:
            return parse_date(value).isoformat()
        except ValueError:
            pass
    return ""


def classify(document_id: str, source_path: str, as_of: date, meta: dict | None = None) -> dict:
    row = {"document_id": document_id, "source_path": source_path, "status": "", "basis": "",
           "effective_date": "", "superseded_by": "", "as_of": as_of.isoformat(), "note": ""}
    path = source_path.replace("\\", "/")
    # Capture API dates before legacy path/manual branches. Legacy status is
    # deliberately retained for old evaluation runs, never used as period proof.
    meta = read_api_meta(path) if meta is None else meta
    row.update(effective_from=_fmt(meta.get("시행일자")), effective_to="", validity_verified=False)
    row["effective_date"] = row["effective_from"]

    if document_id in MANUAL_OVERRIDES:
        row.update(MANUAL_OVERRIDES[document_id], basis="manual")
        return row
    if not is_law_chunk({"source_path": path}):
        row.update(status="not_applicable", basis="reference")
        return row
    for marker, status in (("/과거/", "past"), ("/시행예정/", "scheduled"), ("/현재/", "current")):
        if marker in path:
            row.update(status=status, basis=f"path:{marker.strip('/')}")
            return row
    if "data/data_parsing/law/" in path:
        eff = meta.get("시행일자")
        row["effective_date"] = _fmt(eff)
        if meta.get("현행여부") == "N":
            row.update(status="past", basis="api:현행여부=N")
        elif eff and row["effective_date"] and date.fromisoformat(row["effective_date"]) > as_of:
            row.update(status="scheduled", basis=f"api:시행일자>{as_of.isoformat()}")
        elif meta:
            row.update(status="current", basis="api:현행여부=Y" if meta.get("현행여부") == "Y" else "api:시행일자")
        else:
            row.update(status="current", basis="assumed:law_folder",
                       note="law/ 폴더 법령, 원본에 효력 메타데이터 없음 → 현행으로 추정")
        return row
    row.update(status="unknown", basis="no_marker")
    return row


def parse_date(value: str) -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError("date must be YYYY-MM-DD")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("date must be YYYY-MM-DD")
    return parsed


def temporal_status(metadata: dict, as_of_date: str) -> str:
    """Classify a verified half-open period at the requested date.

    An absent end date is open-ended only with explicit validity proof. API
    current flags and folder names cannot establish historical applicability.
    """
    day = parse_date(as_of_date)
    start = parse_date(metadata["effective_from"]) if metadata.get("effective_from") else None
    end = parse_date(metadata["effective_to"]) if metadata.get("effective_to") else None
    if start and end and end <= start:
        raise ValueError("effective_to must be after effective_from")
    if metadata.get("temporal_conflict"):
        return "UNKNOWN"
    if start and day < start:
        return "SCHEDULED"
    if end and day >= end:
        return "EXPIRED"
    verified = metadata.get("validity_verified") in (True, "true", "True", "1")
    if verified and start and start <= day:
        return "IN_FORCE"
    return "UNKNOWN"


def load_temporal_metadata(path: Path = STATUS_PATH) -> dict[str, dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        required = {"document_id", *TEMPORAL_FIELDS}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f"temporal metadata requires {sorted(required)}")
        out = {}
        for row in reader:
            temporal_status(row, "2000-01-01")  # Validate periods, without freezing their status.
            if row["document_id"] in out:
                raise ValueError("duplicate document_id in temporal metadata")
            out[row["document_id"]] = row
        return out


def load_validity_overrides(path: Path = VALIDITY_OVERRIDES_PATH) -> dict[str, dict]:
    """document_id → 사람이 승인한 시행 기간 행. 파일이 없으면 빈 dict."""
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = set(OVERRIDE_FIELDS) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"validity overrides missing columns: {sorted(missing)}")
        out = {}
        for row in reader:
            doc_id = row["document_id"]
            if doc_id in out:
                raise ValueError(f"duplicate document_id in validity overrides: {doc_id}")
            if row["validity_verified"] not in ("True", "False"):
                raise ValueError(f"validity_verified must be True or False: {doc_id}")
            if not row["basis"]:
                raise ValueError(f"validity override needs basis: {doc_id}")
            for key in ("effective_from", "effective_to"):
                if row[key] and _fmt(row[key]) != row[key]:
                    raise ValueError(f"{key} must be YYYY-MM-DD: {doc_id}")
            temporal_status(row, "2000-01-01")  # 시작일·종료일 순서 확인
            out[doc_id] = row
        return out


def apply_validity_override(row: dict, override: dict) -> dict:
    """classify 결과에 승인된 시행 기간을 덮어쓴다. status·superseded_by·note 가 비어 있으면 기존 값을 둔다."""
    updated = {**row, "basis": override["basis"], "effective_from": override["effective_from"],
               "effective_to": override["effective_to"], "validity_verified": override["validity_verified"] == "True",
               "effective_date": override["effective_from"]}
    for key in ("status", "superseded_by", "note"):
        if override[key]:
            updated[key] = override[key]
    return updated


def build(as_of: date, registry: Path = REGISTRY_PATH, out: Path = STATUS_PATH,
          overrides: Path = VALIDITY_OVERRIDES_PATH) -> list[dict]:
    with registry.open(encoding="utf-8-sig", newline="") as fh:
        rows = [classify(r["document_id"], r.get("source_path") or "", as_of) for r in csv.DictReader(fh)]
    approved = load_validity_overrides(overrides)
    unknown = set(approved) - {r["document_id"] for r in rows}
    if unknown:
        raise ValueError(f"validity overrides name documents not in registry: {sorted(unknown)}")
    rows = [apply_validity_override(r, approved[r["document_id"]]) if r["document_id"] in approved else r
            for r in rows]
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return rows


def load_status(path: Path = STATUS_PATH) -> dict[str, str]:
    """document_id → status. 파일이 없으면 빈 dict(필터를 쓰면 호출 쪽에서 오류)."""
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {r["document_id"]: r["status"] for r in csv.DictReader(fh)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = ap.parse_args(argv)
    if args.cmd == "build":
        rows = build(args.as_of)
        from collections import Counter

        print(f"{STATUS_PATH.relative_to(ROOT).as_posix()}: {len(rows)}건 (as_of={args.as_of})")
        for (status, basis), n in sorted(Counter((r["status"], r["basis"]) for r in rows).items()):
            print(f"  {status:<15} {basis:<28} {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
