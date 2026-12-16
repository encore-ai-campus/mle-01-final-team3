"""보고서 근거를 원문 청크와 대조해 근거별 표와 불일치 목록을 만든다.

보고서(reports.findings)의 법령 근거마다 법령명·조항·청크 ID를 적고, 저장소의 청크 원문과 맞춰 본다.
판정이나 보고서는 바꾸지 않는다. 읽기만 한다.

  # 보고서 JSON 파일에서 (객체 1개, 목록, JSONL 모두 가능)
  python -m scripts.audit_report_evidence --report-json <보고서.json> --out <결과 폴더>
  # 백엔드 DB에서 (DATABASE_URL 환경변수 또는 --database-url)
  python -m scripts.audit_report_evidence --run-id <실행 ID> --out <결과 폴더>
  python -m scripts.audit_report_evidence --review-id <검토 ID> --out <결과 폴더>

결과 폴더
  evidence.csv   근거 한 줄씩: 보고서, 문장, 법령명, 조항, 청크 ID, 대조 결과
  mismatches.csv 불일치만: 어떤 점검에서 무엇이 달랐는지
  summary.json   건수 요약

점검 (CHECKS)
  CHUNK_ID_MISSING   보고서에 청크 ID가 없다
  CHUNK_NOT_FOUND    청크 ID가 저장소에 없다
  DOCUMENT_MISMATCH  보고서의 문서 ID와 청크의 문서 ID가 다르다
  TEXT_MISSING       보고서에 조문 원문(lawText)이 없다
  TEXT_NOT_IN_SOURCE 보고서 조문 원문이 청크 원문에 없다 (띄어쓰기·가운뎃점 차이는 같게 본다)
  ARTICLE_MISMATCH   보고서 조항의 '제N조'와 청크의 조 번호가 다르다
  SPAN_MISMATCH      보고서 조항 위치와 청크 위치(source_span)가 다르다
  PAGE_MISMATCH      보고서 쪽 번호와 청크 쪽 번호가 다르다
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Callable, Iterable

from src.data_chunking import chunk_store as store

CHECKS = ("CHUNK_ID_MISSING", "CHUNK_NOT_FOUND", "DOCUMENT_MISMATCH", "TEXT_MISSING",
          "TEXT_NOT_IN_SOURCE", "ARTICLE_MISMATCH", "SPAN_MISMATCH", "PAGE_MISMATCH")
EVIDENCE_COLUMNS = ("runId", "reviewId", "version", "findingNo", "sentence", "decision", "violationCode",
                    "lawName", "article", "chunkId", "documentId", "sourcePage", "chunkSpan", "result", "issues")
MISMATCH_COLUMNS = ("runId", "reviewId", "version", "findingNo", "lawName", "article", "chunkId",
                    "check", "reportValue", "sourceValue")
# 원문 추출에서 생긴 띄어쓰기·가운뎃점 차이는 같은 글로 본다
_DOTS = str.maketrans({"·": "ㆍ", "•": "ㆍ", "‧": "ㆍ"})
_ARTICLE = re.compile(r"제\s*(\d+)\s*조(?:의\s*(\d+))?")


def compact(text: str | None) -> str:
    return "".join(str(text or "").translate(_DOTS).split())


def _article_no(text: str | None) -> tuple[int, int | None] | None:
    m = _ARTICLE.search(str(text or ""))
    return (int(m.group(1)), int(m.group(2)) if m.group(2) else None) if m else None


def _short(text: str | None, limit: int = 120) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


def check_source(source: dict, chunk: dict | None) -> list[tuple[str, str, str]]:
    """근거 1개 → [(점검 이름, 보고서 값, 원문 값)]. 빈 목록이면 일치."""
    chunk_id = source.get("chunkId")
    if not chunk_id:
        return [("CHUNK_ID_MISSING", "", "")]
    if chunk is None:
        return [("CHUNK_NOT_FOUND", chunk_id, "")]
    issues = []
    doc = source.get("documentId")
    if doc and doc != chunk.get("document_id"):
        issues.append(("DOCUMENT_MISMATCH", doc, str(chunk.get("document_id") or "")))
    text, original = source.get("lawText"), chunk.get("text") or ""
    if not compact(text):
        issues.append(("TEXT_MISSING", "", _short(original)))
    elif compact(text) not in compact(original):
        issues.append(("TEXT_NOT_IN_SOURCE", _short(text), _short(original)))
    ref = source.get("reference") or ""
    reported = _article_no(ref)
    if reported and chunk.get("article") is not None:
        actual = (int(chunk["article"]), int(chunk["article_sub"]) if chunk.get("article_sub") else None)
        if reported != actual:
            issues.append(("ARTICLE_MISMATCH", ref, f"제{actual[0]}조" + (f"의{actual[1]}" if actual[1] else "")))
    span = source.get("sourceSpan")
    if span and chunk.get("source_span") and compact(span) != compact(chunk["source_span"]):
        issues.append(("SPAN_MISMATCH", span, chunk["source_span"]))
    page = source.get("sourcePage")
    if page is not None and chunk.get("source_page") is not None and int(page) != int(chunk["source_page"]):
        issues.append(("PAGE_MISMATCH", str(page), str(chunk["source_page"])))
    return issues


def audit_reports(reports: Iterable[dict], find: Callable[[str], dict | None] = store.find_chunk
                  ) -> tuple[list[dict], list[dict]]:
    """보고서들 → (근거별 줄, 불일치 줄)."""
    cache: dict[str, dict | None] = {}
    evidence, mismatches = [], []
    for report in reports:
        base = {"runId": report.get("runId") or report.get("run_id") or "",
                "reviewId": report.get("reviewId") or report.get("review_id") or "",
                "version": report.get("version") or ""}
        for no, finding in enumerate(report.get("findings") or [], 1):
            for source in finding.get("sources") or []:
                chunk_id = source.get("chunkId") or ""
                if chunk_id and chunk_id not in cache:
                    cache[chunk_id] = find(chunk_id)
                chunk = cache.get(chunk_id)
                issues = check_source(source, chunk)
                law = source.get("title") or ""
                article = source.get("reference") or source.get("sourceSpan") or ""
                evidence.append({**base, "findingNo": no, "sentence": _short(finding.get("text"), 80),
                                 "decision": finding.get("decision") or "", "violationCode": finding.get("violationCode") or "",
                                 "lawName": law, "article": article, "chunkId": chunk_id,
                                 "documentId": source.get("documentId") or "",
                                 "sourcePage": source.get("sourcePage") if source.get("sourcePage") is not None else "",
                                 "chunkSpan": (chunk or {}).get("source_span") or "",
                                 "result": "불일치" if issues else "일치",
                                 "issues": ";".join(name for name, _, _ in issues)})
                mismatches += [{**base, "findingNo": no, "lawName": law, "article": article, "chunkId": chunk_id,
                                "check": name, "reportValue": rep, "sourceValue": src} for name, rep, src in issues]
    return evidence, mismatches


def load_json_reports(path: Path) -> list[dict]:
    raw = path.read_text(encoding="utf-8-sig").strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return [json.loads(line) for line in raw.splitlines() if line.strip()]
    return data if isinstance(data, list) else [data]


def load_db_reports(database_url: str, run_id: str | None, review_id: str | None) -> list[dict]:
    from sqlalchemy import create_engine, text

    where, params = ("run_id = :v", {"v": run_id}) if run_id else ("review_id = :v", {"v": review_id})
    engine = create_engine(database_url)
    try:
        with engine.connect() as conn:
            rows = conn.execute(text(f"SELECT run_id, review_id, version, findings FROM reports WHERE {where} "
                                     "ORDER BY version"), params).mappings().all()
    finally:
        engine.dispose()
    return [{"runId": r["run_id"], "reviewId": r["review_id"], "version": r["version"],
             "findings": r["findings"] if isinstance(r["findings"], list) else json.loads(r["findings"] or "[]")}
            for r in rows]


def write_outputs(out: Path, evidence: list[dict], mismatches: list[dict], reports: int) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for name, columns, rows in (("evidence.csv", EVIDENCE_COLUMNS, evidence),
                                ("mismatches.csv", MISMATCH_COLUMNS, mismatches)):
        with (out / name).open("w", encoding="utf-8-sig", newline="") as fh:  # 엑셀에서 한글이 깨지지 않게
            writer = csv.DictWriter(fh, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
    summary = {"reports": reports, "evidence": len(evidence),
               "matched": sum(r["result"] == "일치" for r in evidence),
               "mismatched": sum(r["result"] == "불일치" for r in evidence),
               "mismatchesByCheck": dict(Counter(m["check"] for m in mismatches))}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--report-json", type=Path)
    src.add_argument("--run-id")
    src.add_argument("--review-id")
    p.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    if args.report_json:
        reports = load_json_reports(args.report_json)
    else:
        if not args.database_url:
            p.error("DB에서 읽으려면 --database-url 또는 DATABASE_URL 환경변수가 필요합니다")
        reports = load_db_reports(args.database_url, args.run_id, args.review_id)
    if not reports:
        p.error("대조할 보고서가 없습니다")
    evidence, mismatches = audit_reports(reports)
    summary = write_outputs(args.out, evidence, mismatches, len(reports))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
