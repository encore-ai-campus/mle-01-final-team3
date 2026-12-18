"""법령·고시 문서의 판 정보와 지문값(sha256)을 한 표로 뽑는다.

검증 1~3단계(공식 출처·최신성·무결성)의 로컬 쪽 근거를 만든다.
- 대상: data/document_status.csv 에서 status 가 not_applicable 이 아닌 문서
- 판 정보: 파싱 파일 메타데이터(법령 API·행정규칙 API·PDF 파서 세 형식) + 본문 첫머리 "[시행 …] […]" 줄
- 지문값: 파싱 파일, 원본 PDF(있으면 기록값과 재계산값 비교), 문서의 청크 본문 묶음

사용: python scripts/verify_document_provenance.py [--out DIR]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATUS = ROOT / "data/document_status.csv"
REGISTRY = ROOT / "data/data_chunking/document_registry.csv"
CHUNKS = ROOT / "data/data_chunking/text_chunks.jsonl"
DEFAULT_OUT = ROOT / "docs/experiments/evidence/document_provenance_2026-12-18"

HEADER_RE = re.compile(r"\[시행\s*([0-9.\s]+)\]\s*\[([^\]]+)\]")
FIELDS = [
    "document_id", "status", "basis", "title", "kind", "number", "promulgated", "effective",
    "official_id", "header_line", "source_path", "source_sha256", "source_pdf", "pdf_sha256_recorded",
    "pdf_sha256_actual", "pdf_check", "chunk_count", "chunk_text_sha256",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def ymd(value) -> str:
    s = re.sub(r"\D", "", str(value or ""))
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 else str(value or "")


def metadata(data: dict) -> dict:
    """세 가지 파싱 형식에서 판 정보를 꺼낸다."""
    if "법령" in data:                                   # 국가법령정보 법령 API
        info = data["법령"].get("기본정보", {})
        return {"title": info.get("법령명_한글", ""), "kind": "법령(API)",
                "number": f"공포 제{info.get('공포번호', '')}호", "promulgated": ymd(info.get("공포일자")),
                "effective": ymd(info.get("시행일자")),
                "official_id": f"법령ID={info.get('법령ID', '')}; 법령키={data['법령'].get('법령키', '')}"}
    if "AdmRulService" in data:                          # 국가법령정보 행정규칙 API
        info = data["AdmRulService"].get("행정규칙기본정보", {})
        return {"title": info.get("행정규칙명", ""), "kind": f"{info.get('행정규칙종류', '')}(API)",
                "number": f"제{info.get('발령번호', '')}호", "promulgated": ymd(info.get("발령일자")),
                "effective": ymd(info.get("시행일자")),
                "official_id": f"행정규칙ID={info.get('행정규칙ID', '')}; 일련번호={info.get('행정규칙일련번호', '')}; 현행여부={info.get('현행여부', '')}"}
    doc = data.get("document", {})                       # PDF 파서
    return {"title": doc.get("title", ""), "kind": doc.get("law_kind") or "PDF",
            "number": doc.get("notice_number", ""), "promulgated": doc.get("promulgated_date") or doc.get("published_date", ""),
            "effective": doc.get("effective_date", ""), "official_id": "",
            "_pdf": doc.get("source_pdf", ""), "_pdf_sha": doc.get("source_pdf_sha256", "")}


_PDF_INDEX: dict[str, list[Path]] | None = None


def find_pdf(name: str, near: Path) -> Path | None:
    """기록된 원본 PDF 경로가 있으면 그대로, 없으면 data/ 아래에서 같은 파일 이름을 찾는다."""
    global _PDF_INDEX
    if not name:
        return None
    for direct in (Path(name), ROOT / name, near.parent / Path(name).name):
        if direct.is_file():
            return direct
    if _PDF_INDEX is None:
        _PDF_INDEX = defaultdict(list)
        for path in (ROOT / "data").rglob("*.pdf"):
            _PDF_INDEX[path.name].append(path)
    hits = _PDF_INDEX.get(Path(name).name, [])
    return hits[0] if hits else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    registry = {r["document_id"]: r for r in csv.DictReader(STATUS.open(encoding="utf-8-sig"))}
    titles = {r["document_id"]: r for r in csv.DictReader(REGISTRY.open(encoding="utf-8-sig"))}
    targets = {k: v for k, v in registry.items() if v["status"] != "not_applicable"}

    chunks: dict[str, list[tuple[str, str]]] = defaultdict(list)
    first_text: dict[str, str] = {}
    with CHUNKS.open(encoding="utf-8") as f:
        for line in f:
            c = json.loads(line)
            if c["document_id"] in targets:
                chunks[c["document_id"]].append((c["chunk_id"], c.get("text", "")))
                first_text.setdefault(c["document_id"], c.get("text", ""))

    rows = []
    for doc_id, st in targets.items():
        src = ROOT / st["source_path"]
        row = {"document_id": doc_id, "status": st["status"], "basis": st["basis"], "source_path": st["source_path"]}
        meta: dict = {}
        if src.exists():
            row["source_sha256"] = sha256_file(src)
            meta = metadata(json.loads(src.read_text(encoding="utf-8")))
            text = json.dumps(json.loads(src.read_text(encoding="utf-8")), ensure_ascii=False)[:20000]
        else:
            row["source_sha256"] = "MISSING"
            text = ""
        header = HEADER_RE.search(first_text.get(doc_id, "") + "\n" + text)
        row["header_line"] = f"[시행 {header.group(1).strip()}] [{header.group(2).strip()}]" if header else ""
        pdf_name, pdf_sha = meta.pop("_pdf", ""), meta.pop("_pdf_sha", "")
        row.update(meta)
        row["title"] = row.get("title") or titles.get(doc_id, {}).get("title", "")
        row["source_pdf"], row["pdf_sha256_recorded"] = pdf_name, pdf_sha
        pdf = find_pdf(pdf_name, src)
        if pdf:
            row["pdf_sha256_actual"] = sha256_file(pdf)
            row["pdf_check"] = ("일치" if row["pdf_sha256_actual"] == pdf_sha else "불일치") if pdf_sha else "기록값 없음"
        else:
            row["pdf_check"] = "원본 PDF 없음" if pdf_name else "PDF 정보 없음"
        items = sorted(chunks.get(doc_id, []))
        row["chunk_count"] = len(items)
        row["chunk_text_sha256"] = hashlib.sha256(
            "\n".join(f"{cid}\t{t}" for cid, t in items).encode("utf-8")).hexdigest() if items else ""
        rows.append(row)

    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / "local_metadata.csv"
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})
    print(f"{len(rows)}건 → {out.resolve().relative_to(ROOT)}")


if __name__ == "__main__":
    main()
