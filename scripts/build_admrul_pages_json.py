"""law.go.kr 행정규칙(고시) 한 판을 쪽(pages) 형식 JSON으로 만든다.

「식품등의 표시기준」처럼 조문이 아니라 Ⅰ./1./가./1) 구조인 고시는 기존 코퍼스에서 PDF 쪽 형식
({"document": …, "pages": [{"page_number", "lines", …}]})으로 들어가 있고, reconcile_chunking_release.rebuild_ocr 로
'{doc}:PG001:S0001' 청크가 된다. 이 스크립트는 같은 형식을 law.go.kr 화면에서 만든다.

- 1쪽: 고시 본문 화면 HTML(admRulInfoR.do). 부칙은 이 판의 마지막 부칙만 남긴다(PDF 인쇄본과 같은 범위).
- 2쪽부터: --attach 로 준 별지·별표 PDF의 각 쪽. document.page_map 에 어느 쪽이 어느 첨부의 몇 쪽인지 남긴다.
- 쪽 번호는 원문 인쇄 쪽수가 아니다(HTML 본문은 쪽이 없다). 인용 위치는 source_span 의 줄 번호와 page_map 으로 찾는다.

사용:
  python scripts/build_admrul_pages_json.py --name "식품등의 표시기준" --seq 2100000263558 \
      --attach "별지 1 표시사항별 세부표시기준=156388521:200203" \
      --out "data/data_parsing/02_일반식품/법령_고시/현재/표시기준/식품등의 표시기준(식품의약품안전처고시)(제2025-60호)(20250829).json"
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from fetch_law_go_kr import SITE, get, html_lines  # noqa: E402

HEADER = re.compile(r"\[시행\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.\]\s*\[([^\]]+?)\s*제(\d{4}-\d+)호,\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.")
BUCHIK = re.compile(r"^부\s*칙(?:\s|$)")
ANNEX_START = re.compile(r"^\[(?:별표|별지|별도)\s*\d")


def body_lines(seq: str) -> tuple[list[str], dict, str, bytes]:
    url = f"{SITE}/LSW/admRulInfoR.do?admRulSeq={seq}"
    raw = get(url)
    lines = html_lines(raw.decode("utf-8", "replace"))
    head = next(i for i, ln in enumerate(lines) if HEADER.search(ln))
    m = HEADER.search(lines[head])
    meta = {"effective_date": f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}",
            "issuing_kind": m.group(4).strip(), "notice_number": f"고시 제{m.group(5)}호",
            "published_date": f"{m.group(6)}-{int(m.group(7)):02d}-{int(m.group(8)):02d}"}
    rest = lines[head + 1:]
    marks = [i for i, ln in enumerate(rest) if BUCHIK.match(ln)]
    if not marks:
        raise ValueError("부칙을 찾지 못했습니다")
    end = next((i for i in range(marks[-1], len(rest)) if ANNEX_START.match(rest[i])), len(rest))
    # 마지막 부칙 뒤 화면 조각(목록 접기 등)은 버린다
    last = [ln for ln in rest[marks[-1]:end] if not re.search(r"return false|src=|접기|펼치기", ln)]
    title = lines[head - 1] if head > 0 else ""
    return [title, lines[head], *rest[:marks[0]], *last], meta, url, raw


def pdf_pages(data: bytes) -> list[list[str]]:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = [[ln.rstrip() for ln in (p.extract_text() or "").splitlines() if ln.strip()] for p in pdf.pages]
    if any("\ufffd" in ln for page in pages for ln in page):
        raise ValueError("PDF 글자에 깨진 문자(U+FFFD)가 있습니다")
    return pages


def build(name: str, seq: str, attachments: list[tuple[str, str, str]]) -> dict:
    body, meta, url, raw = body_lines(seq)
    if body[0] != name:
        body[0] = name
    pages = [{"page_number": 1, "text": "\n".join(body), "lines": body, "character_count": len("".join(body))}]
    page_map = [{"page": 1, "part": "본문(law.go.kr 화면 HTML, 마지막 부칙 포함)", "source_url": url,
                 "source_html_sha256": hashlib.sha256(raw).hexdigest()}]
    for label, fl_seq, cls in attachments:
        file_url = f"{SITE}/LSW/flDownload.do?flSeq={fl_seq}&bylClsCd={cls}"
        data = get(file_url)
        if not data.startswith(b"%PDF"):
            raise ValueError(f"PDF가 아닙니다: {file_url}")
        sha = hashlib.sha256(data).hexdigest()
        for i, lines in enumerate(pdf_pages(data), 1):
            no = len(pages) + 1
            pages.append({"page_number": no, "text": "\n".join(lines), "lines": lines,
                          "character_count": len("".join(lines))})
            page_map.append({"page": no, "part": label, "attachment_page": i, "source_url": file_url,
                             "source_pdf_sha256": sha})
    return {"document": {"title": name, "issuing_authority": "식품의약품안전처", **meta,
                         "admRulSeq": seq, "source_url": url, "page_count": len(pages), "page_map": page_map,
                         "extraction_method": "law.go.kr 고시 화면 HTML + 첨부 PDF(pdfplumber)",
                         "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "replacement_character_count": 0, "quality_warning": None},
            "pages": pages}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", required=True)
    ap.add_argument("--seq", required=True, help="연혁 목록의 행정규칙일련번호(admRulSeq)")
    ap.add_argument("--attach", action="append", default=[], help="'이름=flSeq:bylClsCd' (PDF)")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    attachments = []
    for item in args.attach:
        label, ids = item.rsplit("=", 1)
        fl_seq, cls = ids.split(":")
        attachments.append((label, fl_seq, cls))
    out = args.out if args.out.is_absolute() else ROOT / args.out
    if out.exists():
        raise SystemExit(f"이미 있습니다(덮어쓰지 않음): {out}")
    doc = build(args.name, args.seq, attachments)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"out": out.relative_to(ROOT).as_posix(), **{k: doc["document"][k] for k in (
        "notice_number", "published_date", "effective_date", "page_count")},
        "body_lines": len(doc["pages"][0]["lines"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
