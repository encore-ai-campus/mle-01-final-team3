"""문서별 출처 메타데이터: 법령명·고시(공포)번호·시행일 → 추출 결과 source 에 붙인다.

출처 추적 요구(R1): 추출된 개체·관계마다 '어느 법령의 어느 판, 언제 시행된 조항인가'를 원문 청크와 함께 남긴다.
청크에는 document_id·chunk_id·조항 위치만 있으므로, 법령명·번호·시행일은 문서 단위로 이 표에서 가져온다.

시행일(effective_from) 출처 우선순위 — 값마다 근거(effective_from_basis)를 남긴다:
  1. api            법령 API 원본 메타데이터 '시행일자' (data/document_status.csv)
  2. parsed_json    PDF 파서가 남긴 document.effective_date (law_pdf_parser, data/data_parsing/law/*.json)
  3. text_header    원문 머리말 '[시행 YYYY. M. D.]'
  4. filename       파일명의 '시행YYYYMMDD' 또는 '(YYYYMMDD)' 표기
  5. addendum_on_promulgation  부칙이 '고시(발령)한 날부터 시행'이고 파일명에 그 판의 고시일이 있을 때 고시일.
                   부칙 일부 조항의 별도 시행일(다만 …)은 반영하지 않는다 → 조항 단위 시행일은 사람 확인 대상.
  확인 못 하면 null, basis='unknown'. 고시일·공포일은 시행일과 다르므로 시행일로 쓰지 않는다(promulgated_date 로만).

법령·고시가 아닌 문서(제품 DB·처분 DB 등 document_status='not_applicable')는 law_name·시행일을 null 로 둔다.

생성(텍스트 청크 1회 스캔, 수 초):
  python -m fvsrc.data_extraction.source_meta
출력: data/data_extraction/document_source_meta.json (작아서 커밋 대상)
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = ROOT / "data" / "document_registry.csv"
STATUS_PATH = ROOT / "data" / "document_status.csv"
TEXT_CHUNKS_PATH = ROOT / "data" / "data_chunking" / "text_chunks.jsonl"
META_PATH = ROOT / "data" / "data_extraction" / "document_source_meta.json"

SOURCE_FIELDS = ("document_title", "law_name", "notice_no", "effective_from", "effective_from_basis",
                 "promulgated_date", "document_status")

_HEADER_RE = re.compile(r"\[시행\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?\]")
_FILE_EFFECTIVE_RE = re.compile(r"(?:시행\s*(\d{4})(\d{2})(\d{2}))|(?:\((\d{4})(\d{2})(\d{2})\))")
_FILE_PROMULGATED_RE = re.compile(r"제\s*\d{4}-\d+\s*호\s*[,，+]+\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})")
_ON_PROMULGATION_RE = re.compile(r"(?:고시|발령)\s*(?:한|하는)\s*날\s*(?:부터|로부터)\s*시\s*행")
_NOTICE_RE = re.compile(r"제\s*(\d{4}-\d+)\s*호")


def _ymd(y, m, d) -> str:
    return f"{int(y):04d}-{int(m):02d}-{int(d):02d}"


def _read_csv(path: Path) -> dict[str, dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {r["document_id"]: r for r in csv.DictReader(fh)}


def _parsed_json_meta(source_path: str) -> dict:
    path = ROOT / source_path
    if not source_path or path.suffix != ".json" or not path.exists() or path.stat().st_size > 50_000_000:
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc.get("document", {}) if isinstance(doc, dict) and isinstance(doc.get("document"), dict) else {}


def _text_scan(doc_ids: set[str]) -> tuple[dict[str, str], set[str]]:
    """(문서별 머리말 시행일, '고시한 날부터 시행' 부칙이 있는 문서)."""
    found: dict[str, str] = {}
    on_promulgation: set[str] = set()
    if not TEXT_CHUNKS_PATH.exists():
        return found, on_promulgation
    with TEXT_CHUNKS_PATH.open(encoding="utf-8") as fh:
        for line in fh:
            chunk = json.loads(line)
            doc_id = chunk.get("document_id")
            if doc_id not in doc_ids:
                continue
            text = chunk.get("text") or ""
            if doc_id not in found:
                m = _HEADER_RE.search(text)
                if m:
                    found[doc_id] = _ymd(*m.groups())
            if _ON_PROMULGATION_RE.search(text):
                on_promulgation.add(doc_id)
    return found, on_promulgation


def build(out_path: Path = META_PATH) -> dict:
    registry, status = _read_csv(REGISTRY_PATH), _read_csv(STATUS_PATH)
    legal = {d for d, r in status.items() if r.get("status") not in ("not_applicable", "")}
    headers, on_promulgation = _text_scan(legal)
    docs: dict[str, dict] = {}
    for doc_id, reg in sorted(registry.items()):
        st = status.get(doc_id, {})
        source_path = reg.get("source_path") or st.get("source_path") or ""
        is_legal = doc_id in legal
        parsed = _parsed_json_meta(source_path) if is_legal else {}
        title = parsed.get("title") or reg.get("title") or None
        notice = parsed.get("notice_number") or reg.get("version") or None
        if not notice:
            m = _NOTICE_RE.search(Path(source_path).name)
            notice = f"제{m.group(1)}호" if m else None
        eff, basis = None, "not_applicable" if not is_legal else "unknown"
        if is_legal:
            fname = Path(source_path).name
            fm = _FILE_EFFECTIVE_RE.search(fname)
            for value, b in ((st.get("effective_from"), "api"), (parsed.get("effective_date"), "parsed_json"),
                             (headers.get(doc_id), "text_header"),
                             (_ymd(*[g for g in fm.groups() if g]) if fm else None, "filename")):
                if value:
                    eff, basis = value, b
                    break
        pm = _FILE_PROMULGATED_RE.search(Path(source_path).name)
        promulgated = parsed.get("promulgated_date") or (_ymd(*pm.groups()) if pm else None)
        if is_legal and eff is None and promulgated and doc_id in on_promulgation:
            eff, basis = promulgated, "addendum_on_promulgation"
        docs[doc_id] = {
            "document_title": title,
            "law_name": title if is_legal else None,
            "notice_no": notice if is_legal else None,
            "effective_from": eff,
            "effective_from_basis": basis,
            "promulgated_date": promulgated,
            "document_status": st.get("status") or None,
        }
    out = {
        "description": "document_id → 법령명·번호·시행일(출처 메타). src/data_extraction/source_meta.py 가 생성.",
        "basis_order": ["api", "parsed_json", "text_header", "filename", "addendum_on_promulgation"],
        "documents": docs,
    }
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


@lru_cache(maxsize=1)
def _load() -> dict[str, dict]:
    if not META_PATH.exists():
        return {}
    return json.loads(META_PATH.read_text(encoding="utf-8"))["documents"]


def for_document(document_id: str) -> dict:
    """source_ref 에 붙일 출처 메타. 표에 없는 문서면 빈 dict."""
    return _load().get(document_id, {})


def main() -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    out = build()
    docs = out["documents"].values()
    legal = [d for d in docs if d["law_name"]]
    from collections import Counter
    print(json.dumps({"documents": len(out["documents"]), "legal_documents": len(legal),
                      "effective_from_basis": Counter(d["effective_from_basis"] for d in legal)},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
