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

사용:
  python -m src.retrieval.document_status build [--as-of 2026-12-01]
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import date
from pathlib import Path

from src.retrieval.bm25_retriever import ROOT, is_law_chunk

REGISTRY_PATH = ROOT / "data" / "document_registry.csv"
STATUS_PATH = ROOT / "data" / "document_status.csv"
FIELDS = ["document_id", "status", "basis", "effective_date", "superseded_by", "as_of", "note", "source_path"]
FILTERED_OUT_BY_CURRENT = frozenset({"past", "scheduled"})

# 경로·메타데이터로 판단할 수 없거나 틀리는 문서. 사유를 note 에 남긴다.
MANUAL_OVERRIDES: dict[str, dict] = {
    "e5b90c83fe342dd5": {
        "status": "past", "superseded_by": "bc579008458506dd;cbfc8683ba236d34",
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
    if yyyymmdd and len(yyyymmdd) == 8 and yyyymmdd.isdigit():
        return f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:]}"
    return ""


def classify(document_id: str, source_path: str, as_of: date, meta: dict | None = None) -> dict:
    row = {"document_id": document_id, "source_path": source_path, "status": "", "basis": "",
           "effective_date": "", "superseded_by": "", "as_of": as_of.isoformat(), "note": ""}
    path = source_path.replace("\\", "/")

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
        meta = read_api_meta(path) if meta is None else meta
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


def build(as_of: date, registry: Path = REGISTRY_PATH, out: Path = STATUS_PATH) -> list[dict]:
    with registry.open(encoding="utf-8-sig", newline="") as fh:
        rows = [classify(r["document_id"], r.get("source_path") or "", as_of) for r in csv.DictReader(fh)]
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
