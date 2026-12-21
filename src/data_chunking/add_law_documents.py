"""법령 원문을 코퍼스에 추가한다.

입력 네 가지:
  - 국가법령정보센터 Open API 법령 본문 JSON(최상위 키 '법령') → reconcile_chunking_release.chunk_additional_law
  - 국가법령정보센터 법령 PDF → law_pdf_parser 로 구조 JSON 을 data/data_parsing/law/<법령명>.json 에 쓰고 그것을 청킹
  - law_pdf_parser 가 만든 구조 JSON → law_pdf_parser.chunks
    (scripts/attach_law_annexes.py 로 '법령.별표' 를 붙였으면 별표마다 부모 청크 {doc}:B001… 도 만든다.
     별표 행 청크는 그 뒤 split_law_annexes 를 실행해 만든다)
  - scripts/build_admrul_pages_json.py 가 만든 행정규칙(고시) 쪽 형식 JSON(document + pages)
    → 기존 PDF 고시와 같은 청커(reconcile_chunking_release.rebuild_ocr, ID {doc}:PG001:S0001…)

조항별 시행일(부칙 단서 등)은 청킹 뒤 `python -m src.retrieval.chunk_validity apply` 로 다시 넣는다.

처분 사례가 인용하지만 코퍼스에 없던 법(식품위생법 등)을 넣어 인용 → 원문 조항(LegalProvision) 연결이
되게 하는 용도다. 청크는 팀 청커(reconcile_chunking_release.chunk_additional_law — 등록된 법령 API
원문용)로 만들어 ID 규칙(document_id:A조:P항:I호:M목, 항 없이 바로 호가 오면 A조:I호)이 기존 법령과 같다.
식품표시광고법으로 대조하면 공통 청크 215개의 ID·본문이 같고, 조의N(예: 제4조의2)만 A004:V002:P001 처럼
가지가 조 아래로 정리된다(기존 청크는 A004:P001:V002).

하는 일(멱등 — 같은 파일을 다시 넣으면 그 문서의 청크를 교체):
  1. data/data_chunking/text_chunks.jsonl 에 조문 청크 추가
  2. data/document_registry.csv 에 문서 행 추가(BOM·CRLF 유지)
  3. manifest.json split.parts 의 텍스트 파일 행 수·크기·sha256 갱신
  4. 조항 색인(legal_provision_index.json) 재생성

사용:
  python -m src.data_chunking.add_law_documents "data/data_parsing/law/식품위생법.json" ... [--dry-run]
  python -m src.data_chunking.add_law_documents "C:/…/식품위생법(법률)(제21525호)(20261008).pdf" ...
  python -m src.data_chunking.add_law_documents --sync-registry   # 레지스트리 chunk_path 를 분리 파일 기준으로
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.data_chunking import chunk_store as CS  # noqa: E402
from src.data_chunking import reconcile_chunking_release as RC  # noqa: E402
from src.data_chunking import law_pdf_parser as LP  # noqa: E402

LAW_DIR = ROOT / "data" / "data_parsing" / "law"

REGISTRY_PATH = ROOT / "data" / "document_registry.csv"
REGISTRY_COPY = ROOT / "data" / "data_chunking" / "document_registry.csv"
REGISTRY_NOTE = "법령 원문 추가(처분 인용 연결용)"


def _rel(path: Path) -> str:
    return path.resolve().relative_to(ROOT).as_posix()


def is_pages_notice(data: dict) -> bool:
    """scripts/build_admrul_pages_json.py 가 만든 고시 쪽 형식(document + pages)."""
    return isinstance(data.get("pages"), list) and "notice_number" in data.get("document", {})


def law_meta(data: dict) -> dict:
    if is_pages_notice(data):
        d = data["document"]
        return {"title": d["title"], "version": d["notice_number"].replace("고시 ", ""),
                "promulgated": d.get("published_date"), "effective": d.get("effective_date")}
    if LP.is_parsed_law(data):
        d = data["document"]
        return {"title": d["title"], "version": d["notice_number"], "promulgated": d["promulgated_date"],
                "effective": d["effective_date"]}
    info = data.get("법령", data).get("기본정보", {})
    kind = info.get("법종구분", {})
    kind = kind.get("content") if isinstance(kind, dict) else kind
    number = info.get("공포번호")
    version = f"{kind or ''} 제{number}호".strip() if number else ""
    return {"title": info.get("법령명_한글") or "", "version": version,
            "promulgated": info.get("공포일자"), "effective": info.get("시행일자")}


def _read_registry() -> tuple[list[str], list[dict]]:
    with REGISTRY_PATH.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), list(reader)


def _write_registry(fields: list[str], rows: list[dict]) -> None:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    data = "﻿" + buf.getvalue()
    for path in (REGISTRY_PATH, REGISTRY_COPY):
        if path == REGISTRY_COPY and not path.exists():
            continue
        path.write_bytes(data.encode("utf-8"))


def document_id_for(source_path: str, rows: list[dict]) -> str:
    """이미 등록된 경로면 그 ID, 아니면 경로의 sha256 앞 16자(16진수, 기존 ID와 같은 형식)."""
    for row in rows:
        if row["source_path"] == source_path:
            return row["document_id"]
    return hashlib.sha256(source_path.encode("utf-8")).hexdigest()[:16]


def prepare(path: Path) -> Path:
    """PDF 면 구조 JSON 으로 변환해 law 폴더에 쓰고 그 경로를, JSON 이면 그대로 돌려준다."""
    if path.suffix.lower() != ".pdf":
        return path
    parsed = LP.parse(path)
    out = LAW_DIR / f"{parsed['document']['title']}.json"
    out.write_text(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def annex_parents(data: dict, doc_id: str, source_path: str) -> list[dict]:
    """scripts/attach_law_annexes.py 로 붙인 별표 → 부모 청크({doc}:B001…). 행 청크는 split_law_annexes 가 만든다."""
    units = data.get("법령", {}).get("별표", {}).get("별표단위", [])
    rows = []
    for i, unit in enumerate(units, 1):
        lines = [str(x) for group in unit.get("별표내용", []) for x in (group if isinstance(group, list) else [group])]
        cid = f"{doc_id}:B{i:03d}"
        rows.append(LP._base(doc_id, cid, "appendix", unit["별표제목"] + "\n" + "\n".join(lines), source_path,
                             None, None, f"별표 {int(unit['별표번호'])}"))
    return rows


def chunk_law(path: Path, doc_id: str) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if is_pages_notice(data):   # 고시 쪽 형식: 기존 PDF 고시와 같은 청커(PG001:S0001…)
        rows, _blank = RC.rebuild_ocr(doc_id, _rel(path), False)
        return rows
    if LP.is_parsed_law(data):
        return LP.chunks(data, doc_id, _rel(path)) + annex_parents(data, doc_id, _rel(path))
    if "법령" not in data:
        raise ValueError(f"국가법령정보센터 법령 본문 JSON(최상위 '법령')이 아님: {path}")
    return RC.chunk_additional_law(doc_id, _rel(path))   # 빈 본문은 청커가 건너뛴다


def _rewrite_text_chunks(replace_docs: set[str], new_rows: list[dict]) -> None:
    tmp = CS.TEXT_PATH.with_suffix(".jsonl.tmp")
    with CS.TEXT_PATH.open("rb") as src, tmp.open("wb") as out:
        for line in src:
            doc = line.split(b'"document_id":"', 1)[1].split(b'"', 1)[0].decode()
            if doc not in replace_docs:
                out.write(line)
        for row in new_rows:
            out.write((json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
    tmp.replace(CS.TEXT_PATH)


def _refresh_manifest_text_part() -> None:
    manifest = json.loads(CS.MANIFEST_PATH.read_text(encoding="utf-8"))
    split = manifest.get("split")
    if not split:
        return
    h, n, size, types, text_docs = hashlib.sha256(), 0, 0, Counter(), set()
    with CS.TEXT_PATH.open("rb") as fh:
        for line in fh:
            h.update(line)
            n += 1
            size += len(line)
            types[line.split(b'"chunk_type":"', 1)[1].split(b'"', 1)[0].decode()] += 1
            text_docs.add(line.split(b'"document_id":"', 1)[1].split(b'"', 1)[0].decode())
    for part in split["parts"]:
        if part["kind"] == "text":
            part.update(record_count=n, file_size_bytes=size, sha256=h.hexdigest(), chunk_types=dict(types))
    split["record_count"] = sum(p["record_count"] for p in split["parts"])
    split["document_count"] = len(text_docs | {p["document_id"] for p in split["parts"] if p["kind"] == "records"})
    CS.MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def add(paths: list[Path], dry_run: bool = False) -> list[dict]:
    fields, rows = _read_registry()
    report, new_rows, docs = [], [], set()
    for path in paths:
        path = path if path.is_absolute() else ROOT / path
        if not dry_run:
            path = prepare(path)
        elif path.suffix.lower() == ".pdf":
            raise ValueError("--dry-run 은 JSON 입력만 지원(PDF 는 변환 후 실행)")
        src = _rel(path)
        doc_id = document_id_for(src, rows)
        chunks = chunk_law(path, doc_id)
        meta = law_meta(json.loads(path.read_text(encoding="utf-8")))
        if not meta["title"]:
            raise ValueError(f"법령명_한글 없음: {path}")
        docs.add(doc_id)
        new_rows.extend(chunks)
        report.append({"document_id": doc_id, "title": meta["title"], "version": meta["version"],
                       "effective": meta["effective"], "chunks": len(chunks),
                       "chunk_types": dict(Counter(c["chunk_type"] for c in chunks))})
        if not any(r["document_id"] == doc_id for r in rows):
            row = {f: "" for f in fields}
            row.update(document_id=doc_id, source_path=src, title=meta["title"], version=meta["version"],
                       chunk_path=_rel(CS.TEXT_PATH), registry_note=REGISTRY_NOTE)
            rows.append(row)
    if dry_run:
        return report
    _rewrite_text_chunks(docs, new_rows)
    _write_registry(fields, rows)
    _refresh_manifest_text_part()
    from src.data_extraction import provision_index as PI
    PI.build()
    PI.load.cache_clear()
    return report


def sync_registry_chunk_paths() -> Counter:
    """레지스트리 chunk_path 를 실제 청크가 있는 분리 파일로 맞춘다."""
    text_docs = set()
    with CS.TEXT_PATH.open("rb") as fh:
        for line in fh:
            text_docs.add(line.split(b'"document_id":"', 1)[1].split(b'"', 1)[0].decode())
    record_docs = {p.stem for p in CS.record_paths()}
    fields, rows = _read_registry()
    result = Counter()
    for row in rows:
        doc = row["document_id"]
        if doc in record_docs and doc not in text_docs:
            row["chunk_path"] = _rel(CS.RECORDS_DIR / f"{doc}.jsonl")
            result["records"] += 1
        elif doc in text_docs and doc not in record_docs:
            row["chunk_path"] = _rel(CS.TEXT_PATH)
            result["text"] += 1
        elif doc in text_docs:   # 둘 다 있는 문서: 텍스트 파일 ; 레코드 파일
            row["chunk_path"] = f"{_rel(CS.TEXT_PATH)};{_rel(CS.RECORDS_DIR / f'{doc}.jsonl')}"
            result["both"] += 1
        else:
            result["missing"] += 1
    _write_registry(fields, rows)
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", type=Path)
    ap.add_argument("--dry-run", action="store_true", help="청크만 만들어 보고 파일은 바꾸지 않음")
    ap.add_argument("--sync-registry", action="store_true")
    args = ap.parse_args()
    if args.sync_registry:
        print(dict(sync_registry_chunk_paths()))
    if args.paths:
        print(json.dumps(add(args.paths, args.dry_run), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
