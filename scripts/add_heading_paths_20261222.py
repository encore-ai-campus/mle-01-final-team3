"""Record each chunk's upper headings (원료명·품목 제목) as separate metadata: heading_path.

청킹 규칙 합의서 4절: 본문만으로 대상 항목을 알기 어려운 청크에는 원료명 등 상위 항목명을 별도 정보로
기록한다. 본문에 없는 제목을 청크 본문에 덧붙이지 않는다. 상위 항목명은 검색 문맥과 시행일 적용 범위를
확인하는 데 사용한다.

- 기능성 원료 텍스트 보고서(.txt, 한 문서 = 원료 하나): heading_path = [원료명]. 원료명은 문서 제목에서
  읽고, 제목에 없으면(예: "소비자 리포트(제2024-34호)") 본문 첫머리의 "원료명 …"·"기능성 원료명 …" 줄이나
  둘째 줄에서 읽는다.
- 건강기능식품의 기준 및 규격 같은 쪽 기반 고시: heading_path = [품목 제목, 세부 제목].
  품목 제목은 "2-25 가르시니아캄보지아 추출물" 처럼 번호와 이름만 있는 줄이고, 바로 다음 줄이 "1) …" 또는
  "1. …" 로 시작해야 한다(목차·개정 이력·신구 대비표의 비슷한 줄을 거른다). 세부 제목은 품목 안의
  "3) 최종제품의 요건"·"2. 장비와 재료" 같은 짧은 줄이다. 청크에는 그 청크 첫 줄 시점의 제목을 붙인다
  (청크가 제목 줄로 시작하면 그 제목부터 적용하고, 앞의 개정 표시 줄은 건너뛴다).

Stage order: build_chunking_candidate -> split_effective_date_chunks -> add_penalty_figures_addendum -> this.
text_chunks_dated.jsonl 을 그 자리에서 고친다. 다시 실행해도 결과가 같다(heading_path 를 매번 새로 계산).
"""

import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "tmp/chunking_candidate_20261222"
CHUNKS = CANDIDATE / "text_chunks_dated.jsonl"
REGISTRY = ROOT / "data/document_registry.csv"

NOTICE_NO = re.compile(r"\(?\s*제?\s*\d{4}\s*-\s*\d+\s*호?\s*\)?")
ITEM = re.compile(r"^(\d{1,2}-\d+(?:-\d+)*)\s+([^\s,:：·].{0,48})$")
SUB = re.compile(r"^(\d+)(?:\)|\.)\s*([^\s:：(\d][^:：]{0,18})$")
ITEM_START = re.compile(r"^(?:1\)|1\.)\s*\S")
SUBSCRIPT = re.compile(r"^\d{1,2}$")          # "비타민 B" 다음 줄의 "1" (B1 의 아래 첨자)
# 개정 표시 줄: "고시 제2026-43호(2026. 6. 11.), 시행일(2027.1.1.)". 제목을 찾을 때 건너뛴다.
MARKER = re.compile(r"^\s*고시\s*제?\s*[\d\-]+\s*호?\s*\([^)]*\)\s*,?\s*시행일")


def clean_name(value):
    value = NOTICE_NO.sub(" ", value)
    value = re.sub(r"\(\s*\)", " ", value)
    value = re.sub(r"^[\s·\-_()]+|[\s·\-_,]+$", "", value)
    return re.sub(r"\s+", " ", value).strip()


def ingredient_name(title, chunks):
    match = re.match(r"^\d+_\s*\d+-\d+(?:-\d+)*\s+(.+)$", title)        # 고시형 원료: "1048710_2-1 인삼"
    if match:
        return clean_name(match.group(1)), "title"
    match = re.search(r"(?:리포트|보고서)(.*)$", title)
    if match and clean_name(match.group(1)):
        return clean_name(match.group(1)), "title"
    lines = [ln.strip() for c in chunks[:15] for ln in c["text"].split("\n") if ln.strip()]
    for line in lines:
        match = re.match(r"^원료명\s+(.+)$", line)
        if match and clean_name(match.group(1)):
            return clean_name(match.group(1)), "text"
        match = re.match(r"^기능성\s*원료명\s*(?:인정번호\s*\(\s*\)|\(\s*인정번호\s*\))?\s*(.+)$", line)
        if match:
            value = clean_name(re.split(r"\s+제\s+호|\s+·", match.group(1))[0])
            if value:
                return value, "text"
    if len(lines) > 1 and "리포트" in lines[0]:                         # 둘째 줄: "저분자콜라겐펩타이드 제 호 …"
        value = clean_name(re.split(r"\s+제\s+호|\(제|,", lines[1])[0])
        if value:
            return value, "text"
    return None, None


def item_heading(lines, i):
    """lines[i] 가 품목 제목이면 (번호, "번호 이름") 을, 아니면 None 을 돌려준다."""
    line = lines[i]
    half = len(line) // 2
    if len(line) % 2 == 1 and line[:half] == line[half + 1:]:   # 신구 대비표: "1-17 철 1-17 철"
        line = line[:half]
    match = ITEM.match(line)
    if not match:
        return None
    number, name = match.group(1), match.group(2).strip()
    if ("··" in name or re.search(r"\s\d+$", name) or "개정" in name or re.search(r"다\.$|\.$", name)
            or re.search(r"\d\.\d|\s\d+\.", name)):
        return None
    rest = [ln for ln in lines[i + 1:i + 8] if ln and not MARKER.match(ln)]
    if rest and SUBSCRIPT.match(rest[0]):
        name, rest = name + rest[0], rest[1:]
    following = rest[0] if rest else ""
    child = ITEM.match(following)
    # 다음 줄이 "1) …"·"1. …", 하위 품목("3-1" 아래 "3-1-1"), 또는 같은 번호의 개정 후 제목이면 제목이다.
    if ("<삭" in name or ITEM_START.match(following)
            or (child and (child.group(1).startswith(number + "-") or child.group(1) == number))):
        return number, f"{number} {name}"
    return None


def notice_paths(chunks):
    """문서 안 청크 순서대로 줄을 읽어 각 청크 첫 줄 시점의 [품목…, 세부] 제목을 돌려준다.

    품목은 번호로 층을 만든다: "3-1 비타민 A" 아래 "3-1-1 비타민 A(제1법)" → 두 제목을 모두 남긴다.
    """
    flat = [(n, ln.strip()) for n, c in enumerate(chunks) for ln in c["text"].split("\n")]
    lines = [ln for _, ln in flat]
    stack, sub = [], None          # stack: [(번호, 제목)]
    paths, started, body_seen, end = {}, set(), set(), {}
    for i, (n, line) in enumerate(flat):
        heading = item_heading(lines, i)
        if line and not heading and not MARKER.match(line):
            body_seen.add(n)
        if heading:
            number, title = heading
            stack = [(num, t) for num, t in stack if number.startswith(num + "-")] + [(number, title)]
            sub = None
        elif stack:
            match = SUB.match(line)
            if match:
                sub = f"{match.group(1)}{')' if ')' in line[:4] else '.'} {match.group(2).strip()}"
        current = [t for _, t in stack] + ([sub] if sub else [])
        if n not in started and line and not MARKER.match(line):
            started.add(n)
            paths[n] = current
        elif n not in started:
            paths[n] = current        # 표시 줄만 있는 청크: 청크 끝 시점 제목
        end[n] = current
    for n in end:                     # 제목 줄(과 표시 줄)만 있는 청크는 그 청크가 여는 제목을 쓴다
        if n not in body_seen:
            paths[n] = end[n]
    return paths


def main():
    registry = {r["document_id"]: r for r in csv.DictReader(REGISTRY.open(encoding="utf-8-sig"))}
    rows = [json.loads(line) for line in CHUNKS.read_text(encoding="utf-8").splitlines()]
    by_doc = defaultdict(list)
    for row in rows:
        row.pop("heading_path", None)
        by_doc[row["document_id"]].append(row)
    report = {"reports": 0, "reports_without_name": [], "name_source": defaultdict(int),
              "notice_documents": {}, "chunks_with_path": 0}
    for doc_id, chunks in by_doc.items():
        if all(c["source_path"].endswith(".txt") for c in chunks):
            name, source = ingredient_name(registry[doc_id]["title"], chunks)
            report["reports"] += 1
            if not name:
                report["reports_without_name"].append(doc_id)
                continue
            report["name_source"][source] += 1
            for c in chunks:
                c["heading_path"] = [name]
        elif all(":PG" in c["chunk_id"] for c in chunks) and "기준 및 규격" in registry[doc_id]["title"]:
            paths = notice_paths(chunks)
            count = 0
            for n, c in enumerate(chunks):
                if paths.get(n):
                    c["heading_path"] = paths[n]
                    count += 1
            report["notice_documents"][doc_id] = count
    report["chunks_with_path"] = sum(1 for r in rows if r.get("heading_path"))
    tmp = CHUNKS.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows),
                   encoding="utf-8", newline="\n")
    tmp.replace(CHUNKS)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
