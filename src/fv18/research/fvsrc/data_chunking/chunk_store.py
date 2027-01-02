"""청크 저장소: 텍스트 청크와 구조화 레코드를 나눠 저장하고, 용도별로 읽는다.

배경: structured_chunks.jsonl 225만 행 중 99.2%가 제품·원료 DB 레코드(chunk_type=record)다.
레코드는 결정론 매핑(structured_mapper)으로 그래프에 바로 들어가므로 임베딩·RAG 검색 대상이 아니다.
한 파일에 섞여 있으면 (1) 법령·사례 텍스트를 읽을 때도 4.7GB 를 훑고 (2) 무작위 샘플·검색 상위가
레코드로 채워진다. 그래서 다음처럼 나눈다(원본 줄을 그대로 복사, 재직렬화하지 않음).

  data/data_chunking/text_chunks.jsonl            법령·고시·해설서·사례 등 record 가 아닌 청크
  data/data_chunking/records/<document_id>.jsonl  데이터셋(문서)별 레코드
  data/data_chunking/manifest.json 의 "split"      각 파일의 행 수·크기·sha256·storage_uri

사용:
  python -m fvsrc.data_chunking.chunk_store split [--storage-base gs://bucket/path]
  python -m fvsrc.data_chunking.chunk_store stats
  python -m fvsrc.data_chunking.chunk_store sample --per-stratum 5 [--by document_id] [--include-records]

분리 파일이 없으면 모든 읽기 함수는 원본 structured_chunks.jsonl 로 동작한다.
"""
from __future__ import annotations

import re

import argparse
import hashlib
import json
import random
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

ROOT = Path(__file__).resolve().parents[2]
CHUNK_DIR = ROOT / "data" / "data_chunking"
ORIGINAL_PATH = CHUNK_DIR / "structured_chunks.jsonl"
TEXT_PATH = CHUNK_DIR / "text_chunks.jsonl"
RECORDS_DIR = CHUNK_DIR / "records"
MANIFEST_PATH = CHUNK_DIR / "manifest.json"

RECORD_TYPE = "record"
# 검색(임베딩) 대상 = chunk_schema.json 의 chunk_type 중 record 를 뺀 전부
RETRIEVAL_CHUNK_TYPES = frozenset({"addendum", "appendix", "article", "case", "guide",
                                   "item", "paragraph", "subitem", "table"})
# 검색 색인에 넣지 않는 표 청크. parent=별표·표 전체(내용이 행 청크와 겹치고 길어서 행으로 검색),
# figure=본문 그림의 표(2026-12-22 합의서 3.2절: 숫자만 있어 광고 문구에 엉뚱하게 걸리므로
# 본문 청크가 검색될 때 붙여서만 보여 준다. src/retrieval/figure_attachments.py).
NOT_INDEXED_TABLE_ROLES = frozenset({"parent", "figure"})
# 같은 품목제조보고번호가 여러 데이터셋에 있을 때 검색 색인에 남길 우선순위.
# I1250(품목제조보고: 제품 속성) > C002(품목제조보고 원재료). 원재료는 그래프 CONTAINS 로 연결된다.
PRODUCT_DOC_PRIORITY = ("DOC-8E5CFCD60A", "DOC-D1DABDE9E3")
PRODUCT_KEY_SEMANTICS = "product_report_id"


# ---------------------------------------------------------------- 경로
def _rel(path: Path) -> str:
    return path.resolve().relative_to(ROOT).as_posix()


def is_split() -> bool:
    return TEXT_PATH.exists() and RECORDS_DIR.is_dir()


def record_paths(document_id: str | None = None) -> list[Path]:
    if not RECORDS_DIR.is_dir():
        return []
    if document_id:
        p = RECORDS_DIR / f"{document_id}.jsonl"
        return [p] if p.exists() else []
    return sorted(RECORDS_DIR.glob("*.jsonl"))


def _document_of(chunk_id: str) -> str:
    return chunk_id.split(":", 1)[0]


# ---------------------------------------------------------------- 분리
def split(source: Path | None = None, storage_base: str | None = None) -> dict:
    """원본을 한 번 훑어 텍스트/레코드 파일로 나누고 manifest.json 에 기록한다."""
    source = source or ORIGINAL_PATH
    RECORDS_DIR.mkdir(parents=True, exist_ok=True)
    tmp_text = TEXT_PATH.with_suffix(".jsonl.tmp")
    handles: dict[str, object] = {}
    hashes: dict[str, "hashlib._Hash"] = {}
    counts: Counter = Counter()
    document_ids: set[str] = set()
    sizes: Counter = Counter()
    types: dict[str, Counter] = defaultdict(Counter)
    total = 0

    def sink(key: str, path: Path):
        if key not in handles:
            handles[key] = path.open("wb")
            hashes[key] = hashlib.sha256()
        return handles[key], hashes[key]

    try:
        with source.open("rb") as fh:
            for raw in fh:
                if not raw.strip():
                    continue
                line = raw if raw.endswith(b"\n") else raw + b"\n"
                # chunk_type/document_id 는 행 앞부분에 있으므로 전체 json.loads 를 피한다
                head = json.loads(line) if b'"chunk_type":"' not in line[:400] else None
                if head is None:
                    doc_id = line.split(b'"document_id":"', 1)[1].split(b'"', 1)[0].decode()
                    ctype = line.split(b'"chunk_type":"', 1)[1].split(b'"', 1)[0].decode()
                else:
                    doc_id, ctype = head["document_id"], head["chunk_type"]
                key = f"records/{doc_id}" if ctype == RECORD_TYPE else "text"
                document_ids.add(doc_id)
                path = RECORDS_DIR / f"{doc_id}.jsonl.tmp" if key != "text" else tmp_text
                out, h = sink(key, path)
                out.write(line)
                h.update(line)
                counts[key] += 1
                sizes[key] += len(line)
                types[key][ctype] += 1
                total += 1
    finally:
        for out in handles.values():
            out.close()

    parts = []
    for key in sorted(handles, key=lambda k: (k != "text", k)):
        final = TEXT_PATH if key == "text" else RECORDS_DIR / f"{key.split('/', 1)[1]}.jsonl"
        final.with_suffix(".jsonl.tmp").replace(final)
        rel = _rel(final)
        parts.append({
            "path": rel,
            "kind": "text" if key == "text" else "records",
            "document_id": None if key == "text" else key.split("/", 1)[1],
            "record_count": counts[key],
            "chunk_types": dict(types[key]),
            "file_size_bytes": sizes[key],
            "sha256": hashes[key].hexdigest(),
            "storage_uri": f"{storage_base.rstrip('/')}/{rel}" if storage_base else None,
        })
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {}
    if storage_base:
        manifest["storage_uri"] = f"{storage_base.rstrip('/')}/{_rel(source)}"
    manifest["split"] = {
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_path": _rel(source),
        "source_sha256": manifest.get("sha256"),
        "record_count": total,
        "document_count": len(document_ids),
        "rule": "chunk_type=record → records/<document_id>.jsonl, 그 외 → text_chunks.jsonl (원본 줄 그대로)",
        "storage_base": storage_base,
        "parts": parts,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest["split"]


def verify_split() -> list[str]:
    """manifest 의 행 수·sha256 과 실제 분리 파일을 비교한다. 문제 목록을 반환(빈 목록 = 정상)."""
    split_info = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")).get("split")
    if not split_info:
        return ["manifest.json 에 split 정보가 없음"]
    problems = []
    for part in split_info["parts"]:
        path = ROOT / part["path"]
        if not path.exists():
            problems.append(f"없음: {part['path']}")
            continue
        h, n = hashlib.sha256(), 0
        with path.open("rb") as fh:
            for line in fh:
                h.update(line)
                n += 1
        if n != part["record_count"] or h.hexdigest() != part["sha256"]:
            problems.append(f"불일치: {part['path']} rows={n}/{part['record_count']}")
    if sum(p["record_count"] for p in split_info["parts"]) != split_info["record_count"]:
        problems.append("분리 파일 행 수 합계가 원본과 다름")
    return problems


# ---------------------------------------------------------------- 읽기
def _iter_file(path: Path, needle: str | None) -> Iterator[dict]:
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if needle and needle not in line:
                continue
            try:
                yield json.loads(line)
            except ValueError:
                continue


def _files_for(document_id: str | None, chunk_types: set[str] | None) -> list[Path]:
    if not is_split():
        return [ORIGINAL_PATH]
    want_text = chunk_types is None or bool(set(chunk_types) - {RECORD_TYPE})
    want_records = chunk_types is None or RECORD_TYPE in chunk_types
    files = [TEXT_PATH] if want_text else []
    if want_records:
        files += record_paths(document_id)
    return files


def iter_chunks(*, document_id: str | None = None, chunk_id: str | None = None,
                chunk_types: Iterable[str] | None = None, limit: int = 0,
                source: Path | None = None) -> Iterator[dict]:
    """조건에 맞는 청크를 읽는다. 분리 파일이 있으면 필요한 파일만 연다.

    source 를 주면 그 파일 하나만 읽는다(예전 --jsonl 동작).
    """
    types = set(chunk_types) if chunk_types else None
    if source is not None:
        files = [source]
    elif chunk_id and not document_id and is_split():
        # chunk_id 는 보통 document_id 로 시작한다 → 텍스트 + 그 문서의 레코드 파일만 연다
        files = _files_for(_document_of(chunk_id), types)
    else:
        files = _files_for(document_id, types)
    needle = f'"{chunk_id}"' if chunk_id else (f'"{document_id}"' if document_id else None)
    n = 0
    found = False
    for path in files:
        for rec in _iter_file(path, needle):
            if document_id and rec.get("document_id") != document_id:
                continue
            if chunk_id and rec.get("chunk_id") != chunk_id:
                continue
            if types and rec.get("chunk_type") not in types:
                continue
            found = True
            yield rec
            n += 1
            if limit and n >= limit:
                return
    # chunk_id 가 document_id 로 시작하지 않는 예외: 나머지 파일에서 찾는다
    if chunk_id and not found and source is None and is_split():
        rest = [p for p in [TEXT_PATH, *record_paths()] if p not in files]
        for path in rest:
            for rec in _iter_file(path, needle):
                if rec.get("chunk_id") == chunk_id:
                    yield rec
                    return


def find_chunk(chunk_id: str, source: Path | None = None) -> dict | None:
    return next(iter_chunks(chunk_id=chunk_id, source=source), None)


def product_key(rec: dict) -> str | None:
    """검색 색인 중복 제거 키. 제품 레코드는 품목제조보고번호."""
    if rec.get("record_id_semantics") == PRODUCT_KEY_SEMANTICS and rec.get("original_id"):
        return f"product:{rec['original_id']}"
    return None


def iter_retrieval_chunks(*, include_records: bool = False,
                          exclude_law_headings: bool = False) -> Iterator[dict]:
    """임베딩·검색 색인에 넣을 청크. 기본은 텍스트 청크만(별표·표의 부모 청크는 빼고 행 청크를 넣는다).

    include_records=True 면 레코드도 넣되, 같은 품목제조보고번호는 한 번만 넣는다
    (PRODUCT_DOC_PRIORITY 순서로 먼저 나온 레코드를 남김). 원천 레코드 파일은 그대로 둔다.
    """
    for rec in iter_chunks(chunk_types=RETRIEVAL_CHUNK_TYPES):
        if rec.get("table_role") in NOT_INDEXED_TABLE_ROLES:   # 별표 전체(부모)·본문 그림 표는 제외
            continue
        if (exclude_law_headings and rec.get("chunk_type") == "guide"
                and re.match(r"^제\s*\d+\s*[장절](?!\w)", rec.get("text") or "")
                and str(rec.get("source_path") or "").startswith("data/data_parsing/law/")):
            continue
        yield rec
    if not include_records:
        return
    seen: set[str] = set()
    paths = record_paths() if is_split() else [ORIGINAL_PATH]
    order = {d: i for i, d in enumerate(PRODUCT_DOC_PRIORITY)}
    paths.sort(key=lambda p: (order.get(p.stem, len(order)), p.name))
    for path in paths:
        for rec in _iter_file(path, None):
            if rec.get("chunk_type") != RECORD_TYPE:
                continue
            key = product_key(rec)
            if key:
                if key in seen:
                    continue
                seen.add(key)
            yield rec


def stratified_sample(per_stratum: int, *, by: str = "chunk_type", seed: int = 20261201,
                      include_records: bool = True, chunk_types: Iterable[str] | None = None) -> list[dict]:
    """층(by: chunk_type | document_id | chunk_type+document_id)마다 최대 per_stratum 개를 뽑는다.

    레코드는 문서별 층으로 나눠(chunk_type 기준이어도 record 는 document_id 로 세분) 한 데이터셋이
    record 층을 독차지하지 않게 한다. 층마다 저수지 표집이라 한 번만 훑는다.
    """
    rng = random.Random(seed)
    seen: Counter = Counter()
    picks: dict[str, list[dict]] = defaultdict(list)
    types = set(chunk_types) if chunk_types else (None if include_records else set(RETRIEVAL_CHUNK_TYPES))
    for rec in iter_chunks(chunk_types=types):
        ctype, doc = rec.get("chunk_type"), rec.get("document_id")
        if by == "document_id":
            stratum = doc
        elif by == "chunk_type+document_id" or ctype == RECORD_TYPE:
            stratum = f"{ctype}|{doc}"
        else:
            stratum = ctype
        seen[stratum] += 1
        bucket = picks[stratum]
        if len(bucket) < per_stratum:
            bucket.append(rec)
        else:
            j = rng.randrange(seen[stratum])
            if j < per_stratum:
                bucket[j] = rec
    return [rec for stratum in sorted(picks) for rec in picks[stratum]]


def stats() -> dict:
    """chunk_type·문서별 분포. 분리돼 있으면 manifest 로 바로 답한다."""
    if is_split() and MANIFEST_PATH.exists():
        info = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")).get("split")
        if info:
            return {"source": "manifest", "record_count": info["record_count"],
                    "parts": [{k: p[k] for k in ("path", "record_count", "chunk_types", "file_size_bytes")}
                              for p in info["parts"]]}
    by_type: Counter = Counter()
    for rec in iter_chunks():
        by_type[rec.get("chunk_type")] += 1
    return {"source": "scan", "chunk_types": dict(by_type)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("split")
    sp.add_argument("--source", type=Path, default=None)
    sp.add_argument("--storage-base", default=None, help="공유 저장소 기준 URI(예: gs://team-bucket/v2026-11-26)")
    sub.add_parser("verify")
    sub.add_parser("stats")
    sa = sub.add_parser("sample")
    sa.add_argument("--per-stratum", type=int, default=5)
    sa.add_argument("--by", choices=["chunk_type", "document_id", "chunk_type+document_id"], default="chunk_type")
    sa.add_argument("--include-records", action="store_true")
    sa.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    if args.cmd == "split":
        info = split(args.source, args.storage_base)
        print(json.dumps({"record_count": info["record_count"],
                          "parts": [(p["path"], p["record_count"]) for p in info["parts"]]}, ensure_ascii=False, indent=2))
    elif args.cmd == "verify":
        problems = verify_split()
        print("OK" if not problems else "\n".join(problems))
        raise SystemExit(1 if problems else 0)
    elif args.cmd == "stats":
        print(json.dumps(stats(), ensure_ascii=False, indent=2))
    else:
        rows = stratified_sample(args.per_stratum, by=args.by, include_records=args.include_records)
        text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        if args.out:
            args.out.write_text(text, encoding="utf-8")
            print(f"{len(rows)} rows → {args.out}")
        else:
            print(Counter(r["chunk_type"] for r in rows))


if __name__ == "__main__":
    main()
