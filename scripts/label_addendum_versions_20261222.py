"""Record which amendment notice each addendum (부칙) chunk belongs to.

한 고시 전문에는 개정 때마다 붙은 부칙이 차례로 실려 있어 같은 문서 안에 "부칙 제1조"가 여러 개 있다
(건강기능식품의 기준 및 규격 전문에는 40개). 2026-12-22 결정에 따라 부칙 청크마다 판을 적는다.

- addendum_notice: "제2026-32호" (고시 번호), addendum_date: "2026-04-13" (발령일, 읽을 수 없으면 None)
- addendum_official_check: 공식 연혁에서 같은 번호·발령일을 찾았으면 "일치", 아니면 "찾지 못함".
- addendum_current: 그 문서의 현행 판(문서 목록표의 고시 번호, 없으면 문서 안 마지막 부칙 머리글) 부칙이면
  True. 시행일 근거로는 이것만 쓴다.
- addendum_version_source: 판을 읽은 곳. "부칙 머리글"(부칙 <제2023-58호, 2023.9.18.>), "개정 이력 표"
  (기준 및 규격 전문의 "46 ○ 고시 제2026-32호 … (2026. 4. 13.)" 행 아래 "부 칙"), "문서 제목"(일부개정고시처럼
  문서 자체가 그 고시인 경우). 공식 연혁과 대조한 결과는 OFFICIAL_HISTORY 에 있다.
- provision_label: "부칙 제1조" → "부칙(제2026-32호) 제1조"

판 정하기: 문서 안 줄을 차례로 읽으며 마지막으로 나온 부칙 머리글의 판을 쓴다. 청크의 판은 그 청크 첫 줄
시점의 판이다. 다음 판 머리글이 청크 중간에 섞여 있으면 그 청크는 앞 판으로 두고(청크·ID 유지), 다음 판은
그 뒤 청크부터 센다. 과거 판 부칙도 검색에는 그대로 남고, 시행일 근거로는 현행 판 부칙만 쓴다(정책은 합의서).
Stage order: ... -> mark_continued_chunks_20261222 -> this. text_chunks_dated.jsonl 을 그 자리에서 고친다.
"""

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "tmp/chunking_candidate_20261222"
CHUNKS = CANDIDATE / "text_chunks_dated.jsonl"
REPORT = CANDIDATE / "addendum_versions_report.json"
REGISTRY = ROOT / "data/document_registry.csv"

HEADER = re.compile(
    r"^부\s*칙\s*[<(〈]\s*제?\s*(\d{4})\s*[-\s]\s*(\d+)\s*호"
    r"(?:\s*[,，]?\s*(\d{4})\s*[.\s]\s*(\d{1,2})\s*[.\s]\s*(\d{1,2})(?!\d))?")
BARE = re.compile(r"^부\s*칙\s*$")
ROW = re.compile(r"^(\d{1,2})\s*○\s*고시\s*제?\s*(\d{4})\s*-\s*(\d+)\s*호")
DATE = re.compile(r"\(\s*(\d{4})\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.?\s*\)")
TITLE_NOTICE = re.compile(r"제\s*(\d{4})\s*-\s*(\d+)\s*호\s*[,，+\s]+\s*(\d{4})\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})")
LOOKAHEAD = 7          # 머리글이 여러 줄로 쪼개진 OCR("부 / 칙 / <제2024-23호 / 2024 / 6 / 11>")

# 공식 연혁(국가법령정보센터 연혁행정규칙 목록, 2026-12-22 확인)에서 번호·발령일이 일치한 판.
# 문서 ID → {고시 번호: 발령일}. 원문 값과 다르면 공식 값을 쓰고 출처에 "+공식 연혁"을 붙인다.
# 이 목록에 없는 판은 addendum_official_check="찾지 못함"으로 남긴다.
# 대조 기록: docs/데이터/청크_규칙_적용_진행기록_2026-12-22.md 15절.
_HFF_STANDARD = {  # 건강기능식품의 기준 및 규격 (2009-38호 이후 연혁만 목록에 있음)
    "제2009-38호": "2009-06-29", "제2009-153호": "2009-09-10", "제2010-86호": "2010-11-25",
    "제2011-25호": "2011-06-21", "제2011-68호": "2011-11-17", "제2012-108호": "2012-11-07",
    "제2013-186호": "2013-06-05", "제2013-207호": "2013-08-16", "제2014-124호": "2014-06-05",
    "제2014-204호": "2014-12-30", "제2016-29호": "2016-04-20", "제2016-143호": "2016-12-21",
    "제2017-113호": "2017-12-28", "제2018-12호": "2018-02-28", "제2018-67호": "2018-09-05",
    "제2019-10호": "2019-02-25", "제2019-70호": "2019-08-23", "제2019-82호": "2019-09-24",
    "제2019-91호": "2019-10-16", "제2019-110호": "2019-11-25", "제2019-149호": "2019-12-30",
    "제2020-42호": "2020-05-28", "제2020-63호": "2020-07-10", "제2020-92호": "2020-09-23",
    "제2021-25호": "2021-03-25", "제2021-65호": "2021-07-29", "제2021-95호": "2021-11-23",
    "제2022-25호": "2022-03-31", "제2022-69호": "2022-09-15", "제2023-14호": "2023-02-17",
    "제2023-50호": "2023-07-24", "제2023-91호": "2023-12-27", "제2024-16호": "2024-03-20",
    "제2025-11호": "2025-03-05", "제2026-32호": "2026-04-13", "제2026-43호": "2026-06-11",
}
OFFICIAL_HISTORY: dict[str, dict[str, str]] = {
    "c6e1f86dbab0f4c7": _HFF_STANDARD,
    "4875117b2d645c67": {"제2026-43호": "2026-06-11"},
    "caa14f8565f4921f": {"제2020-129호": "2020-12-29", "제2022-25호": "2022-03-31", "제2023-20호": "2023-03-08"},
    "b0936351581da6bb": {"제2026-70호": "2026-10-23"},
    "bb51bc2a5017baec": {"제2021-89호": "2021-11-10"},
    "e5b90c83fe342dd5": {"제2024-23호": "2024-06-11"},
    "d7d6aa742889bf9d": {"제2013-225호": "2013-09-27", "제2017-93호": "2017-11-16",
                         "제2019-114호": "2019-11-28", "제2023-58호": "2023-09-18"},
    "8beddd917de081dd": {"제2026-61호": "2026-08-14"},
    "cf8d6313492fa1c6": {"제2018-86호": "2018-11-02", "제2019-100호": "2019-10-28"},
    "48310e25251a7f7a": {"제2025-60호": "2025-08-29"},
    "459be586daf265c7": {"제2026-37호": "2026-05-12"},
    "5840bab5b8cfa0a8": {"제2026-37호": "2026-05-12"},
    "6a65a41e5979de6c": {"제2025-61호": "2025-08-29"},
    "5080265feb5e1e6f": {"제2026-66호": "2026-09-15"},
    # 과징금 고시 부칙은 국가법령정보센터 원문 JSON(AdmRulService) 부칙내용에서 옮겼다.
    "DOC_표시·광고의 공정화에 관한 법": {"제2026-7호": "2026-06-11"},
}


def version(year, number, y=None, m=None, d=None):
    date = f"{int(y):04d}-{int(m):02d}-{int(d):02d}" if y and m and d and 1 <= int(m) <= 12 and 1 <= int(d) <= 31 \
        else None
    return {"notice": f"제{int(year)}-{int(number)}호", "date": date}


def document_version(registry_row):
    match = TITLE_NOTICE.search(registry_row["source_path"]) or TITLE_NOTICE.search(registry_row["title"])
    return dict(version(*match.groups()), source="문서 제목") if match else None


def label_versions(chunks, registry_row):
    """문서 안 청크 순서대로 읽어 각 청크 첫 줄 시점의 부칙 판을 돌려준다. 머리글이 아직 없으면 None."""
    flat = [(n, line.strip()) for n, c in enumerate(chunks) for line in c["text"].split("\n") if line.strip()]
    lines = [line for _, line in flat]
    current, row = None, None
    first_seen, result = set(), {}
    for i, (n, line) in enumerate(flat):
        match = ROW.match(line)
        if match:
            row = dict(version(match[2], match[3]), source="개정 이력 표", row=int(match[1]))
            for later in lines[i:i + 10]:          # 쪽이 넘어가면 날짜 줄이 몇 줄 뒤에 온다
                date = DATE.search(later)
                if date:
                    row["date"] = version(match[2], match[3], *date.groups())["date"]
                    break
        if re.match(r"^부\s*(칙|$)", line):
            joined = " ".join(lines[i:i + LOOKAHEAD])
            header = HEADER.match(joined)
            if header:
                current = dict(version(*header.groups()), source="부칙 머리글")
            elif BARE.match(line) or re.match(r"^부\s*$", line):
                current = dict(row) if row else document_version(registry_row)
        if n not in first_seen:
            first_seen.add(n)
            result[n] = dict(current) if current else None
    return result, (current or {}).get("notice")


def relabel(label, notice):
    if label and re.match(r"^부\s*칙", label):
        rest = re.sub(r"^부\s*칙\s*(<[^>]*>)?\s*", "", label)
        return f"부칙({notice})" + (f" {rest}" if rest else "")
    return f"부칙({notice})"


def main():
    registry = {r["document_id"]: r for r in csv.DictReader(REGISTRY.open(encoding="utf-8-sig"))}
    rows = [json.loads(line) for line in CHUNKS.read_text(encoding="utf-8").splitlines()]
    by_doc = defaultdict(list)
    for row in rows:
        by_doc[row["document_id"]].append(row)
    report = {"addendum_chunks": 0, "by_source": Counter(), "official_check": Counter(), "current": 0, "current_notice": {},
              "current_differs_from_last_header": {}, "without_date": [], "without_version": [],
              "documents": {}}
    for doc_id, chunks in by_doc.items():
        if not any(c["chunk_type"] == "addendum" for c in chunks):
            continue
        reg = registry.get(doc_id, {"source_path": "", "title": ""})
        versions, last_notice = label_versions(chunks, reg)
        # 현행 판: 문서 목록표 판이 고시 번호면 그것, 아니면(빈 값·날짜) 문서 안 마지막 부칙 머리글의 판
        registry_notice = re.sub(r"\s", "", reg.get("version") or "")
        current_notice = registry_notice if re.fullmatch(r"제\d{4}-\d+호", registry_notice) else last_notice
        report["current_notice"][doc_id] = current_notice
        if last_notice and current_notice != last_notice:
            report["current_differs_from_last_header"][doc_id] = f"{current_notice} / 마지막 머리글 {last_notice}"
        fallback = document_version(reg)
        groups = Counter()
        for n, chunk in enumerate(chunks):
            if chunk["chunk_type"] != "addendum":
                continue
            for key in ("addendum_notice", "addendum_date", "addendum_version_source", "addendum_official_check",
                        "addendum_current"):
                chunk.pop(key, None)
            base = re.sub(r"^부칙\([^)]*\)", "부칙", chunk.get("provision_label") or "")
            found = versions.get(n) or fallback
            report["addendum_chunks"] += 1
            if not found:
                report["without_version"].append(chunk["chunk_id"])
                chunk["provision_label"] = base or None
                continue
            source = found["source"]
            date = found["date"]
            official = OFFICIAL_HISTORY.get(doc_id, {}).get(found["notice"])
            if official and official != date:
                date, source = official, f"{source}+공식 연혁"
            chunk["addendum_official_check"] = "일치" if official else "찾지 못함"
            # 현행 판 부칙: 문서 목록표의 판(version)과 같은 고시. 시행일 근거로는 이것만 쓴다.
            chunk["addendum_current"] = found["notice"] == current_notice
            report["current"] += chunk["addendum_current"]
            report["official_check"][chunk["addendum_official_check"]] += 1
            chunk["addendum_notice"] = found["notice"]
            chunk["addendum_date"] = date
            chunk["addendum_version_source"] = source
            chunk["provision_label"] = relabel(base, found["notice"])
            report["by_source"][source] += 1
            groups[f"{found['notice']} {date or '날짜 미확인'}"] += 1
            if not date:
                report["without_date"].append(chunk["chunk_id"])
        report["documents"][doc_id] = dict(groups)
    duplicates = Counter((r["document_id"], r["provision_label"]) for r in rows if r["chunk_type"] == "addendum")
    report["same_label_in_document"] = sorted(f"{d} {l} x{k}" for (d, l), k in duplicates.items() if k > 1)
    tmp = CHUNKS.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows),
                   encoding="utf-8", newline="\n")
    tmp.replace(CHUNKS)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("addendum_chunks", "by_source", "official_check", "current", "without_date", "without_version")},
                     ensure_ascii=False))
    print("same label:", report["same_label_in_document"][:20])


if __name__ == "__main__":
    main()
