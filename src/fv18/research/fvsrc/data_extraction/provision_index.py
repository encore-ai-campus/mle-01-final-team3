"""법조항 색인: citation_key(법령명|조|조의|항|호|목) → 원문 조항 provision_id 후보.

Neo4j 스키마 설계서 v1.1: LegalProvision 키 = provision_id(document_id:chunk_id). 청크 ID가 이미
`document_id:` 로 시작하므로 provision_id = chunk_id 이다. 조항 노드는 문서 버전별로 하나씩 생긴다
(PART_OF LegalProvision N : LegalDocument 1).

처분 사례·위반유형 코드처럼 "식품위생법 제36조" 형태로만 조항을 아는 인용은 이 색인으로 원문 조항을 찾는다.
- 후보 순서(앞이 우선): 문서 상태(data/document_status.csv 우선, 없으면 경로 폴더)
  현재 > 미표기 > 시행예정 > 과거, 같은 상태면 고시 번호(제YYYY-NN호) 최신 우선,
  그다음 document_id. 같은 문서 안에서 키가 겹치면(부칙의 조 번호 재시작 등) 먼저 나온 청크(본칙)를 쓴다.
- 코퍼스에 원문이 없는 법(예: 식품위생법)은 색인에 없다 → 조항 노드를 만들지 않는다.

생성(전체 청크 1회 스캔, 수 분):
  python -m fvsrc.data_extraction.provision_index
출력: data/data_extraction/legal_provision_index.json (작아서 커밋 대상)
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

try:
    from . import normalization as N
except ImportError:  # 스크립트로 직접 실행할 때
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from fvsrc.data_extraction import normalization as N

from fvsrc.data_chunking.law_positions import normalize_positions

ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = ROOT / "data" / "document_registry.csv"
CHUNKS_PATH = ROOT / "data" / "data_chunking" / "structured_chunks.jsonl"
TEXT_CHUNKS_PATH = ROOT / "data" / "data_chunking" / "text_chunks.jsonl"   # chunk_store split 결과(있으면 우선)
MANIFEST_PATH = ROOT / "data" / "data_chunking" / "manifest.json"
INDEX_PATH = ROOT / "data" / "data_extraction" / "legal_provision_index.json"

LEGAL_CHUNK_TYPES = ("article", "paragraph", "item", "subitem")
_STATUS_RANK = {"current": 0, "unspecified": 1, "scheduled": 2, "past": 3}
_VERSION_RE = re.compile(r"(\d{4})-(\d+)")


def provision_id_for_chunk(document_id: str, chunk_id: str) -> str:
    """스키마 v1.1 provision_id = document_id:chunk_id. chunk_id 가 이미 document_id 로 시작하면 그대로."""
    return chunk_id if chunk_id.startswith(f"{document_id}:") else f"{document_id}:{chunk_id}"


STATUS_PATH = ROOT / "data" / "document_status.csv"
# document_status.csv 상태 → 색인 상태. 상태표에 없거나 판단 불가면 경로로 판단한다.
_STATUS_FROM_TABLE = {"current": "current", "past": "past", "scheduled": "scheduled"}


def _status_table() -> dict[str, str]:
    if not STATUS_PATH.exists():
        return {}
    with STATUS_PATH.open(encoding="utf-8-sig", newline="") as fh:
        return {r["document_id"]: r["status"] for r in csv.DictReader(fh)}


def document_status(source_path: str, table_status: str | None = None) -> str:
    """상태표(document_status.csv, API 시행일·수동 확인 포함)를 우선하고, 없으면 경로 폴더로 판단한다.
    경로만 보면 법령 API 폴더(law/) 문서는 판 구분이 안 돼 과거 판이 고시 번호로 앞설 수 있다."""
    if table_status in _STATUS_FROM_TABLE:
        return _STATUS_FROM_TABLE[table_status]
    if "/과거/" in source_path:
        return "past"
    if "시행예정" in source_path:
        return "scheduled"
    if "/현재/" in source_path:
        return "current"
    return "unspecified"


def _version_order(version: str) -> tuple[int, int]:
    m = _VERSION_RE.search(version or "")
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _registry() -> dict[str, dict]:
    with REGISTRY_PATH.open(encoding="utf-8-sig", newline="") as fh:
        return {r["document_id"]: r for r in csv.DictReader(fh)}


def default_chunks_path() -> Path:
    """조문 청크만 필요하므로 분리된 텍스트 청크 파일이 있으면 그것을 읽는다(4.7GB → 수십 MB)."""
    return TEXT_CHUNKS_PATH if TEXT_CHUNKS_PATH.exists() else CHUNKS_PATH


def build(chunks_path: Path | None = None, out_path: Path = INDEX_PATH) -> dict:
    chunks_path = chunks_path or default_chunks_path()
    registry = _registry()
    statuses = _status_table()
    documents: dict[str, dict] = {}
    per_doc: dict[str, dict[str, str]] = {}   # document_id → {citation_key: provision_id} (첫 청크)
    in_doc_dups = Counter()
    with chunks_path.open(encoding="utf-8") as fh:
        for chunk in normalize_positions(json.loads(line) for line in fh
                                         if '"article":null' not in line):
            if chunk.get("chunk_type") not in LEGAL_CHUNK_TYPES or chunk.get("article") is None:
                continue
            doc_id = chunk["document_id"]
            reg = registry.get(doc_id, {})
            law_name = N.canonical_law_name(reg.get("title"))
            if not law_name:
                continue
            if doc_id not in documents:
                documents[doc_id] = {"law_name": law_name, "version": reg.get("version") or None,
                                     "status": document_status(reg.get("source_path") or chunk.get("source_path") or "",
                                                               statuses.get(doc_id))}
            key = N.citation_key({"law_name": law_name, "law_name_trusted": True, "article": chunk["article"],
                                  "article_sub": chunk.get("article_sub"),
                                  "paragraph": chunk.get("paragraph"), "item": chunk.get("item"),
                                  "item_sub": chunk.get("item_sub"),
                                  "subitem": chunk.get("subitem")})
            slot = per_doc.setdefault(doc_id, {})
            if key in slot:
                in_doc_dups[doc_id] += 1
                continue
            slot[key] = provision_id_for_chunk(doc_id, chunk["chunk_id"])

    def doc_order(doc_id: str):
        d = documents[doc_id]
        ver = _version_order(d["version"] or "")
        return (_STATUS_RANK[d["status"]], -ver[0], -ver[1], doc_id)

    provisions: dict[str, list[dict]] = {}
    for doc_id in sorted(per_doc, key=doc_order):
        for key, pid in per_doc[doc_id].items():
            provisions.setdefault(key, []).append({"provision_id": pid, "document_id": doc_id})

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {}
    index = {
        "description": "citation_key(법령명|조|조의|항|호|목) → provision_id 후보. 목록의 첫 항목이 해석 결과.",
        "chunks_sha256": manifest.get("sha256"),
        "chunks_data_version": manifest.get("data_version"),
        "preference": "status current > unspecified > scheduled > past, 고시 번호 최신, document_id",
        "documents": dict(sorted(documents.items())),
        "in_document_duplicate_keys": dict(sorted(in_doc_dups.items())),
        "provisions": dict(sorted(provisions.items())),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return index


@lru_cache(maxsize=1)
def load(path: str = str(INDEX_PATH)) -> dict:
    p = Path(path)
    if not p.exists():
        return {"documents": {}, "provisions": {}}
    return json.loads(p.read_text(encoding="utf-8"))


def resolve(citation_key: str | None) -> dict | None:
    """citation_key → 우선 후보 {provision_id, document_id}. 원문 코퍼스에 없으면 None."""
    if not citation_key:
        return None
    candidates = load()["provisions"].get(citation_key)
    return candidates[0] if candidates else None


def main() -> None:
    ap = argparse.ArgumentParser(description="법조항 색인 생성")
    ap.add_argument("--chunks", type=Path, default=None, help="기본: text_chunks.jsonl(있으면) → structured_chunks.jsonl")
    ap.add_argument("--out", type=Path, default=INDEX_PATH)
    args = ap.parse_args()
    index = build(args.chunks, args.out)
    print(json.dumps({"documents": len(index["documents"]), "citation_keys": len(index["provisions"]),
                      "ambiguous_keys": sum(len(v) > 1 for v in index["provisions"].values()),
                      "in_document_duplicates": sum(index["in_document_duplicate_keys"].values()),
                      "out": str(args.out)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
