"""구조화 법령(law_pdf_parser) 문서의 후보 청크를 원문 조문 트리와 대조한다.

verify_chunking_release 는 이 문서들을 쪽·줄 위치가 없다는 이유로 건너뛴다
(parsed_law_documents_not_line_checked). 여기서는 원문 JSON의 articles 를
조 → 항 → 호 → 목 순서로 펼쳐 후보 청크와 하나씩 맞춘다.

- 조문: 순서, 청크 유형, 조·항·호 번호, 본문(글자 그대로)
- 별표(원문의 '법령'.'별표'.'별표단위'가 있는 경우): 하위 행을 이어 붙이면 원문과 같은지,
  최상위 청크가 '제목 + 원문'인지. 공백과 표 선 문자는 비교에서 뺀다.

사용:
  python scripts/audit_structured_law_sources_20261222.py [후보 청크 경로]
결과: tmp/chunking_candidate_20261222/structured_law_source_audit.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "tmp" / "chunking_candidate_20261222" / "text_chunks_dated.jsonl"
OUTPUT = ROOT / "tmp" / "chunking_candidate_20261222" / "structured_law_source_audit.json"
PROVISION_TYPES = ("article", "paragraph", "item", "subitem")
TABLE_CHARS = re.compile(r"[\s│├┤┬┴┼─┌┐└┘|]")


def _num(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def walk(article: dict):
    art = article["article"]
    yield "article", art, None, None, article["text"]
    for para in article.get("paragraphs") or []:
        p = para.get("paragraph")
        yield "paragraph", art, p, None, para["text"]
        for item in para.get("items") or []:
            yield "item", art, p, item["item"], item["text"]
            for sub in item.get("subitems") or []:
                yield "subitem", art, p, item["item"], sub["text"]
    for item in article.get("items") or []:
        yield "item", art, None, item["item"], item["text"]
        for sub in item.get("subitems") or []:
            yield "subitem", art, None, item["item"], sub["text"]


def _flat(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(_flat(v) for v in value)
    return ""


def audit_document(rows: list[dict], source: dict) -> dict:
    provisions = [r for r in rows if r["chunk_type"] in PROVISION_TYPES]
    expected = [u for a in source["articles"] for u in walk(a)]
    got = [(r["chunk_type"], _num(r.get("article")), _num(r.get("paragraph")), _num(r.get("item")), r["text"])
           for r in provisions]
    mismatches = []
    for i in range(max(len(expected), len(got))):
        e = expected[i] if i < len(expected) else None
        g = got[i] if i < len(got) else None
        if e is None or g is None or e[0] != g[0] or e[1:4] != g[1:4] or e[4] != g[4]:
            mismatches.append({"position": i, "source": e and list(e[:4]) + [e[4][:80]],
                               "chunk": g and list(g[:4]) + [g[4][:80]],
                               "chunk_id": provisions[i]["chunk_id"] if i < len(provisions) else None})
    result = {"provision_source": len(expected), "provision_chunks": len(got),
              "provision_mismatch_count": len(mismatches), "provision_mismatches": mismatches[:20]}

    annexes = ((source.get("법령") or {}).get("별표") or {}).get("별표단위")
    appendix = [r for r in rows if r["chunk_type"] == "appendix"]
    if annexes:
        annexes = annexes if isinstance(annexes, list) else [annexes]
        groups: dict[str, list[dict]] = defaultdict(list)
        for r in appendix:
            groups[r["chunk_id"].split(":")[1]].append(r)
        annex_problems = []
        for no, unit in enumerate(annexes, 1):
            part = groups.get(f"B{no:03d}", [])
            parent = [r for r in part if r.get("parent_id") is None]
            kids = [r for r in part if r.get("parent_id")]
            src = TABLE_CHARS.sub("", _flat(unit.get("별표내용")))
            rows_ok = TABLE_CHARS.sub("", "".join(r["text"] for r in kids)) == src
            parent_ok = (len(parent) == 1 and TABLE_CHARS.sub("", parent[0]["text"])
                         == TABLE_CHARS.sub("", unit.get("별표제목") or "") + src)
            if not (rows_ok and parent_ok):
                annex_problems.append({"annex": no, "rows_match": rows_ok, "parent_match": parent_ok})
        result.update({"annex_source": len(annexes), "appendix_chunks": len(appendix),
                       "annex_problem_count": len(annex_problems), "annex_problems": annex_problems})
    elif appendix:
        result.update({"appendix_chunks": len(appendix), "annex_problem_count": len(appendix),
                       "annex_problems": ["원문에 별표단위가 없는데 별표 청크가 있음"]})
    return result


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else CANDIDATE
    by_source: dict[str, list[dict]] = defaultdict(list)
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            if not row["source_path"].endswith(".txt"):
                by_source[row["source_path"]].append(row)
    report = {}
    for source_path, rows in by_source.items():
        try:
            source = json.loads((ROOT / source_path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(source, dict) or "pages" in source:
            continue
        if (source.get("document") or {}).get("parser") != "law_pdf_parser":
            continue
        doc = rows[0]["document_id"]
        report[doc] = {"title": source["document"].get("title"), "source_path": source_path,
                       **audit_document(rows, source)}
    problems = sum(r["provision_mismatch_count"] + r.get("annex_problem_count", 0) for r in report.values())
    summary = {"candidate": str(path), "document_count": len(report),
               "provision_count": sum(r["provision_source"] for r in report.values()),
               "appendix_chunk_count": sum(r.get("appendix_chunks", 0) for r in report.values()),
               "problem_count": problems}
    OUTPUT.write_text(json.dumps({"summary": summary, "documents": report}, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    for doc, r in report.items():
        print(f"{doc} 조문 {r['provision_source']:>4}/{r['provision_chunks']:>4} 불일치 {r['provision_mismatch_count']}"
              f" | 별표 청크 {r.get('appendix_chunks', 0):>3} 문제 {r.get('annex_problem_count', 0)}  {r['title']}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
