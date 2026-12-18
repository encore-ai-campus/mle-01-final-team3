"""국가법령정보센터(law.go.kr) 현행 법령 본문 화면 → 법령 구조 JSON.

Open API 키나 PDF 없이, 사이트가 본문을 그릴 때 쓰는 화면(lsInfoR.do)의 HTML 을 받아
law_pdf_parser.parse_lines 로 조·항·호·목 구조를 만든다. 결과 형식은 PDF 파서와 같아서
add_law_documents 로 그대로 코퍼스에 넣을 수 있다.

- 본문만 쓴다(부칙·별표 제외). PDF 파서와 같은 범위다.
- 원본 PDF 지문값 대신 받은 HTML 의 지문값(source_html_sha256)과 주소(source_url)를 남긴다.
- 출력 파일 이름: data/data_parsing/law/<법령명>(<종류>)(제N호)(<시행일>).json  — 옛 판 파일을 덮어쓰지 않는다.

사용:
  python scripts/fetch_law_go_kr.py "식품 등의 표시ㆍ광고에 관한 법률" ["방문판매 등에 관한 법률 시행령" ...]
  python scripts/fetch_law_go_kr.py "<행정규칙명>=<행정규칙일련번호>"     # 고시의 특정 판(연혁 목록의 admRulSeq)
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.data_chunking import law_pdf_parser as LP  # noqa: E402

SITE = "https://www.law.go.kr"
LAW_DIR = ROOT / "data" / "data_parsing" / "law"
UA = {"User-Agent": "Mozilla/5.0"}
TAG = re.compile(r"""<(?:[^>"']|"[^"]*"|'[^']*')*>""")
BLOCK_END = re.compile(r"</(?:p|div|li|h\d|tr|table|dd|dt)>|<br\s*/?>", re.I)


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def current_version(name: str) -> dict:
    """현행 법령 화면에서 lsiSeq·시행일을 찾는다."""
    page = get(f"{SITE}/{urllib.parse.quote('법령')}/{urllib.parse.quote(re.sub(r'\s+', '', name))}").decode("utf-8", "replace")
    seq = re.search(r"lsiSeq\s*[:=]\s*'?(\d+)", page)
    ef = re.search(r"efYd\s*[:=]\s*'?(\d{8})", page)
    if not seq:
        raise ValueError(f"lsiSeq 를 찾지 못함: {name}")
    return {"lsiSeq": seq.group(1), "efYd": ef.group(1) if ef else ""}


def html_lines(raw: str) -> list[str]:
    text = re.sub(r"<(script|style)\b.*?</\1>", "", raw, flags=re.S | re.I)
    text = BLOCK_END.sub("\n", text)
    # 속성값 안에 '>'·'<' 가 들어간 태그(onclick="…('<…>')…")도 통째로 지운다
    text = html.unescape(TAG.sub("", text))
    lines = []
    for ln in text.splitlines():
        ln = re.sub(r"[ \t\u00a0]+", " ", ln).strip()
        ln = re.sub(r"^부\s+칙", "부칙", ln)          # 화면의 "부      칙" 머리를 파서가 아는 모양으로
        if ln:
            lines.append(ln)
    return lines


def to_json(name: str, url: str, extra: dict) -> Path:
    """본문 화면 HTML → 구조 JSON 파일. 법령·행정규칙 공통."""
    raw = get(url)
    lines = html_lines(raw.decode("utf-8", "replace"))
    head = next((i for i, ln in enumerate(lines) if LP.HEADER_META_RE.search(ln)), None)
    if head is None:
        raise ValueError(f"[시행 …] 머리말 없음: {name}")
    body = [(1, name), (1, lines[head])] + [(1, ln) for ln in lines[head + 1:]]
    parsed = LP.parse_lines(name, body)
    doc = parsed["document"]
    doc.update(source_url=url, source_html_sha256=hashlib.sha256(raw).hexdigest(),
               retrieved_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
               extraction_method="law.go.kr 본문 화면 HTML + rule_law_structure", **extra)
    doc.pop("source_pdf", None)
    doc.pop("source_pdf_sha256", None)
    kind, number = doc["notice_number"].split(" 제")
    out = LAW_DIR / f"{name}({kind})(제{number.rstrip('호')}호)({doc['effective_date'].replace('-', '')}).json"
    out.write_text(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"out": out.relative_to(ROOT).as_posix(), "number": doc["notice_number"],
                      "effective": doc["effective_date"], "articles": doc["article_count"],
                      "excluded_future_versions": len(doc["excluded_future_versions"])}, ensure_ascii=False))
    return out


def fetch(name: str) -> Path:
    """법령의 현행 판."""
    ver = current_version(name)
    url = f"{SITE}/LSW/lsInfoR.do?lsiSeq={ver['lsiSeq']}&efYd={ver['efYd']}&chrClsCd=010202&ancYnChk=0"
    return to_json(name, url, {"lsiSeq": ver["lsiSeq"]})


def fetch_admrul(name: str, seq: str) -> Path:
    """행정규칙(고시)의 특정 판. seq 는 연혁 목록의 행정규칙일련번호(admRulSeq)."""
    return to_json(name, f"{SITE}/LSW/admRulInfoR.do?admRulSeq={seq}", {"admRulSeq": seq})


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="+", help="법령명. 행정규칙은 '이름=행정규칙일련번호'")
    for name in ap.parse_args().names:
        if "=" in name:
            fetch_admrul(*name.rsplit("=", 1))
        else:
            fetch(name)


if __name__ == "__main__":
    main()
