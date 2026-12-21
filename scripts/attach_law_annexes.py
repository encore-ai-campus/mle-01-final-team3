"""law.go.kr에서 받은 법령 구조 JSON에 별표 원문(PDF 텍스트)을 붙인다.

fetch_law_go_kr.py 는 본문만 받는다(부칙·별표 제외). 이 스크립트는 같은 판의 본문 화면(document.source_url)에서
[별표 N] 목록과 PDF 내려받기 주소를 찾아 PDF 글자를 뽑고, 법령 API JSON과 같은 모양
("법령" → "별표" → "별표단위")으로 그 JSON 파일에 넣는다. 그러면
  - add_law_documents 가 별표마다 부모 청크({doc}:B001…)를 만들고
  - split_law_annexes 가 부모를 행 청크({doc}:B001:R001…)로 나눈다(다른 법령 별표와 같은 규칙).

별지(서식)는 넣지 않는다. 별표마다 PDF 주소와 SHA-256을 남겨 원문을 다시 확인할 수 있게 한다.

사용:
  python scripts/attach_law_annexes.py "data/data_parsing/law/식품 등의 표시ㆍ광고에 관한 법률 시행규칙(총리령)(제2173호)(20261126).json"
"""
from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SITE = "https://www.law.go.kr"
UA = {"User-Agent": "Mozilla/5.0"}
ANNEX = re.compile(r"bylInfoDiv\('(\d+)'\);\"\s*href=\"#AJAX\">\s*\[별표\s*(\d+)(?:의(\d+))?\]\s*([^<]*)</a>(.*?)</li>", re.S)
PDF_LINK = re.compile(r'flSeq=(\d+)&amp;bylClsCd=(\d+)">\s*<img alt="PDF')


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
        return r.read()


def annex_links(page: str) -> list[dict]:
    out = []
    for m in ANNEX.finditer(page):
        pdf = PDF_LINK.search(m.group(5))
        if not pdf:
            raise ValueError(f"별표 {m.group(2)}의 PDF 주소가 없습니다")
        out.append({"number": int(m.group(2)), "branch": int(m.group(3)) if m.group(3) else None,
                    "title": html.unescape(m.group(4)).strip(),
                    "url": f"{SITE}/LSW/flDownload.do?flSeq={pdf.group(1)}&bylClsCd={pdf.group(2)}"})
    return out


def pdf_lines(data: bytes) -> list[str]:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    if "\ufffd" in text:
        raise ValueError("PDF 글자에 깨진 문자(U+FFFD)가 있습니다")
    return [line.rstrip() for line in text.splitlines() if line.strip()]


def attach(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    url = data["document"]["source_url"]
    links = annex_links(get(url).decode("utf-8", "replace"))
    if not links:
        raise ValueError(f"별표 목록을 찾지 못했습니다: {url}")
    units = []
    for link in links:  # 순서 = 청크 번호(B001…): 하나도 빼지 않는다
        raw = get(link["url"])
        if not raw.startswith(b"%PDF"):
            raise ValueError(f"PDF가 아닙니다: {link['url']}")
        lines = pdf_lines(raw)
        label = f"{link['number']}" + (f"의{link['branch']}" if link["branch"] else "")
        if not any(f"[별표 {label}]" in line for line in lines[:3]):
            raise ValueError(f"별표 {label} PDF 첫머리에 '[별표 {label}]'가 없습니다")
        units.append({"별표번호": f"{link['number']:04d}", "별표가지번호": f"{link['branch'] or 0:02d}",
                      "별표제목": link["title"], "별표내용": [lines],
                      "source_url": link["url"], "source_pdf_sha256": hashlib.sha256(raw).hexdigest()})
    data["법령"] = {"별표": {"별표단위": units},
                   "attached": {"by": "scripts/attach_law_annexes.py", "from": url,
                                "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "extraction_method": "law.go.kr 별표 PDF + pdfplumber"}}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return [{"별표": u["별표번호"], "제목": u["별표제목"], "줄": len(u["별표내용"][0])} for u in units]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", type=Path)
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    path = args.path if args.path.is_absolute() else ROOT / args.path
    print(json.dumps(attach(path), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
