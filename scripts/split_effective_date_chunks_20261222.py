"""Split chunks that mix current and 2027-01-01 text, and emit their validity rows.

The two 「건강기능식품의 기준 및 규격」 PDFs print each revision inline: the text in
force today, then a notice line such as "고시 제2026-43호(2026. 6. 11.), 시행일(2027.1.1.)",
then the text that replaces it on 2027-01-01. One chunk therefore carries two
applicability periods, which no single effective date can express.

Stage order: prepare_source_text_candidate -> build_chunking_candidate -> this script.
Rerunning is safe: the input is the build output, which still holds the unsplit chunks.

Outputs
  text_chunks_dated.jsonl            candidate chunks with the mixed ones split
  chunk_validity_overrides_2027.csv  rows for src.retrieval.chunk_validity (release step)
  chunk_validity_overrides.csv       the candidate's date file: data/chunk_validity_overrides.csv + the rows
                                     above. corpus.load_index_chunks reads it next to text_chunks_dated.jsonl,
                                     so dates stay out of the chunk text (청킹 규칙 합의서 13절)
  effective_date_split_report.json   what was split and why, for review

Only the revised side gets a start date here. Whether the text above a notice line
stops applying cannot be read off the marker: some revisions replace those items,
others only add an item or renumber the list, and telling them apart needs the
신구조문대비표. Those chunks are listed in the report as pending review instead, so no
end date is asserted without proof. End dates are set only where 부칙 제1조 단서 and the
revised text agree that a whole section is deleted (제3. 2. 2-48, 제4. 3. 3-25-1, 제4. 3. 3-35).

부칙 제1조 단서 (pages 38-39 of 건강기능식품의 기준 및 규격_(제1~제3)_개정.json):
  고시 제2026-32호: 제3. 2. 2-49, 제4. 3. 3-82
  고시 제2026-43호: 제3. 2. 2-10 3), 2-11 3), 2-15 3), 2-18 1)~4), 2-25 1)·3),
                   2-27 3), 2-32 1)·3), 2-47 2)·4), 2-48, 제4. 3. 3-25-1, 3-35

Dates follow src.retrieval.document_status.temporal_status, where effective_to is
exclusive. validity_verified stays False for every row: the 2027-01-01 date is read
from the notice line in the PDF and still needs the law.go.kr check that
data/chunk_validity_overrides.csv records as "manual:law.go.kr <date>".
"""

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CANDIDATE = ROOT / "tmp/chunking_candidate_20261222"
INPUT = CANDIDATE / "text_chunks.jsonl"
OUTPUT = CANDIDATE / "text_chunks_dated.jsonl"
OVERRIDES = CANDIDATE / "chunk_validity_overrides_2027.csv"
DATES = CANDIDATE / "chunk_validity_overrides.csv"
CURRENT_DATES = ROOT / "data/chunk_validity_overrides.csv"
REPORT = CANDIDATE / "effective_date_split_report.json"

EFFECTIVE = "2027-01-01"
BASIS = "pdf:기준규격 개정 표시줄 + 부칙 제1조 단서(시행일 2027.1.1.) 2026-12-22"
# 2026-12-22 law.go.kr 고시전문 ZIP(제2026-43호, flSeq=165051455)의 부칙과 대조했다.
# 제2026-43호·제2026-32호 부칙 제1조 단서의 시행 조항 목록과 표시줄 23개가 후보와 모두 같다.
VERIFIED_NOTE = "law.go.kr 고시전문 부칙 제1조 단서와 대조 완료(제2026-43호, 제2026-32호) 2026-12-22"
EVIDENCE_URL = "https://www.law.go.kr/행정규칙/건강기능식품의기준및규격"

# "고시 제2026-43호(2026. 6. 11.), 시행일(2027.1.1.)" — the line that opens a revised block.
MARKER = re.compile(r"^\s*고시\s*제?\s*[\d\-]+\s*호?\s*\([^)]*\)\s*,?\s*시행일\s*\(\s*2027\.\s*1\.\s*1\.\s*\)\s*$")
SPAN = re.compile(r"^page (\d+), lines (\d+)-(\d+)$")

# The only chunk with two revised blocks. The revised text mirrors the numbering of the
# block just above it, so the first block covers item (2) alone and current text resumes
# at item (3). Hand-checked against page 119 of 건강기능식품의 기준 및 규격_(제1~제3)_개정.
TWO_BLOCK_SPLITS = {
    "c6e1f86dbab0f4c7:PG119:S0487": [(0, 1), (1, 3), (3, 7), (7, 14)],
}

# Whole sections that 부칙 제1조 단서 deletes or adds on 2027-01-01. Only the section's
# first or last chunk carries a notice line, so the body chunks need the date from here.
# Ranges are inclusive, cover the split parts, and were read off the source pages.
SECTION_RANGES = [
    {"document_id": "c6e1f86dbab0f4c7", "first": "c6e1f86dbab0f4c7:PG183:S0694",
     "last": "c6e1f86dbab0f4c7:PG183:S0698:E001", "effect": "expires",
     "note": "제3. 2. 2-48 영지버섯 자실체 추출물 삭제: 부칙 제1조 단서 + 개정후 '2-48. <삭 제>'"},
    {"document_id": "7721de8f3c4fa1a9", "first": "7721de8f3c4fa1a9:PG272:S0611:E001",
     "last": "7721de8f3c4fa1a9:PG275:S0618", "effect": "expires",
     "note": "제4. 3. 3-25-1 베타글루칸(제1법) 삭제: 부칙 제1조 단서 + 개정후 '<삭제>'"},
    {"document_id": "7721de8f3c4fa1a9", "first": "7721de8f3c4fa1a9:PG345:S0771:E001",
     "last": "7721de8f3c4fa1a9:PG351:S0780", "effect": "expires",
     "note": "제4. 3. 3-35 콜레스테롤 삭제: 부칙 제1조 단서 + 개정후 '<삭제>'"},
    {"document_id": "7721de8f3c4fa1a9", "first": "7721de8f3c4fa1a9:PG556:S1225",
     "last": "7721de8f3c4fa1a9:PG558:S1231", "effect": "starts",
     "note": "제4. 3. 3-82 키토바이오스 신설: 부칙 제1조 단서 + PG556:S1224 개정후 제목"},
]

# 개정 전 내용 검토표. 표시 줄 위의 개정 전 항목이 2027-01-01에 바뀌는지는 표시 줄만으로 알 수 없다.
# 개정 후 블록이 같은 항목을 다시 적으면 교체, 새 번호만 적으면 추가다. 개정 후 블록이 다시 적지
# 않은 앞 번호 항목은 그대로 남는다(개정 후 블록이 (4)부터 시작하면 (1)~(3)은 바뀌지 않음).
# 번호만 바뀐 항목(예: (5) 잔류용매 → (4) 잔류용매)은 옛 번호가 더는 맞지 않으므로 교체로 본다.
#   ("replaced", 설명)          개정 전 부분 전체가 2027-01-01에 대체 → 종료일
#   ("added", 설명)             개정 후 블록이 새 항목만 추가 → 종료일 없음
#   ("partial", 남는 줄 수, 설명) 앞쪽 줄은 그대로 남고 나머지가 대체 → 둘로 나눠 뒤쪽에만 종료일
#   ("section", 설명)           SECTION_RANGES 가 절 전체 삭제로 날짜를 넣음
# 표시 줄이 있는 청크는 개정 전 부분마다(위에서부터) 한 항목씩 적는다. 2026-12-22 원문 대조.
D1, D2 = "c6e1f86dbab0f4c7", "7721de8f3c4fa1a9"
OLD_TEXT_REVIEW = {
    f"{D1}:PG119:S0487": [("replaced", "2-10 3)(2) 일일섭취량 24~27mg → 37~45mg"),
                          ("replaced", "2-10 3)(3) 섭취 시 주의사항 → (가)~(마)")],
    f"{D1}:PG120:S0492": [("added", "2-11 3) (1)(2) 유지, (3) 섭취 시 주의사항 신설")],
    f"{D1}:PG127:S0514": [("added", "2-15 3) (1)(2) 유지, (3) 섭취 시 주의사항 신설")],
    f"{D1}:PG135:S0531": [("replaced", "2-18 1) 제조기준 (1)~(4) 전부 개정, (4) 삭제")],
    f"{D1}:PG136:S0533": [("partial", 3, "2-18 2) (3) 인지질 중 포스파티딜콜린 유지; (4) 콜레스테롤 삭제, (5)~(7) → (4)~(6)")],
    f"{D1}:PG136:S0534": [("partial", 2, "2-18 3) (1) 기능성 내용 유지; (2) 일일섭취량·(3) 섭취 시 주의사항 개정")],
    f"{D1}:PG137:S0536": [("replaced", "2-18 4) (6) 납·(7) 대장균군 → (5)·(6)")],
    f"{D1}:PG148:S0571": [("added", "2-25 1) (1)~(3) 유지, (4) 제조 시 유의사항 신설")],
    f"{D1}:PG149:S0574": [("replaced", "2-25 3)(3) 섭취 시 주의사항 (나)~(라) → (가)~(바) 전부 개정")],
    f"{D1}:PG162:S0612": [("replaced", "2-32 1) (1) 원재료 개정, (2)(3) 신설")],
    f"{D1}:PG162:S0614": [("partial", 2, "2-32 3) (1) 기능성 내용 유지; (2) 일일섭취량 개정, (3) 신설")],
    f"{D1}:PG181:S0690": [("added", "2-47 2) (1)~(4) 유지, (5) 요오드 전분 반응 신설")],
    f"{D1}:PG182:S0693": [("added", "2-47 4) (1)~(4) 유지, (5) 요오드 전분 반응 시험법 신설")],
    f"{D1}:PG183:S0698": [("section", "2-48 절 전체 삭제")],
    f"{D1}:PG185:S0700": [("partial", 9, "2-49 1) (1)(2) 유지; (3) 기능성분 함량 개정")],
    f"{D1}:PG186:S0702": [("replaced", "2-49 2) (3) 중금속·(4) 대장균군 → (4)·(5), (3) 키토바이오스 신설")],
    f"{D1}:PG187:S0705": [("partial", 4, "2-49 4) (1)~(3) 유지; (4)·(5) → (5)·(6), (4) 키토바이오스 신설")],
    f"{D2}:PG272:S0611": [("section", "3-25-1 절 전체 삭제")],
    f"{D2}:PG345:S0771": [("section", "3-35 절 전체 삭제")],
}
# 표시 줄이 첫 줄인 청크나 표시 줄 아래 개정 블록이 대체하는 개정 전 내용이 앞 청크에 있는 경우.
# 이 청크들에는 표시 줄이 없다. 3-82는 신설이라 PG556:S1224 의 앞 청크는 해당 없음.
PREDECESSOR_REVIEW = {
    f"{D1}:PG136:S0535": ("partial", 5, "2-18 4) (1)~(3) 유지; (4) 콜레스테롤 삭제, (5) 잔류용매 → (4) [PG137:S0536 개정후]"),
    f"{D1}:PG148:S0573": ("partial", 4, "2-25 3) (1)(2) 유지; (3) 섭취 시 주의사항 (가) 개정 [PG149:S0574 개정후]"),
    f"{D1}:PG152:S0585": ("partial", 2, "2-27 3) (1) 기능성 내용 유지; (2)(3) 개정 [PG153:S0586 개정후]"),
    f"{D1}:PG186:S0703": ("replaced", "2-49 3) (1)(2) 전부 개정, (3) 신설 [PG187:S0704 개정후]"),
}


def sub_span(span, start, stop):
    """Narrow 'page 119, lines 1-14' to the chunk text lines [start, stop)."""
    match = SPAN.match(span or "")
    if not match:
        raise ValueError(f"unexpected source_span: {span}")
    page, first = int(match.group(1)), int(match.group(2))
    return f"page {page}, lines {first + start}-{first + stop - 1}"


def segments(lines, markers, chunk_id):
    """[(start, stop), ...] over the chunk's lines, alternating current and revised."""
    if chunk_id in TWO_BLOCK_SPLITS:
        return TWO_BLOCK_SPLITS[chunk_id]
    if len(markers) != 1:
        raise ValueError(f"{chunk_id}: {len(markers)} markers, no reviewed boundary")
    cut = markers[0]
    return [(0, len(lines))] if cut == 0 else [(0, cut), (cut, len(lines))]


def plan_parts(chunk, lines, markers):
    """[(start, stop, status, note)] for one chunk. status: new·expires·keep·added·section·plain."""
    cid = chunk["chunk_id"]
    if not markers:
        review = PREDECESSOR_REVIEW.get(cid)
        if review is None:
            return [(0, len(lines), "plain", "")]
        if review[0] == "replaced":
            return [(0, len(lines), "expires", review[1])]
        kind, keep, note = review
        assert kind == "partial" and 0 < keep < len(lines), cid
        return [(0, keep, "keep", note), (keep, len(lines), "expires", note)]
    segs = segments(lines, markers, cid)
    if len(segs) == 1:
        return [(0, len(lines), "new", "표시줄이 첫 줄: 청크 전체가 2027-01-01 시행 내용")]
    old = [seg for seg in segs if not MARKER.match(lines[seg[0]])]
    reviews = OLD_TEXT_REVIEW.get(cid)
    if reviews is None or len(reviews) != len(old):
        raise ValueError(f"{cid}: 개정 전 부분 {len(old)}개에 대한 검토가 OLD_TEXT_REVIEW 에 없음")
    out, queue = [], list(reviews)
    for start, stop in segs:
        if MARKER.match(lines[start]):
            out.append((start, stop, "new", "개정 후 내용: 2027-01-01 시행"))
            continue
        review = queue.pop(0)
        if review[0] == "partial":
            _, keep, note = review
            assert 0 < keep < stop - start, cid
            out += [(start, start + keep, "keep", note), (start + keep, stop, "expires", note)]
        else:
            out.append((start, stop, {"replaced": "expires", "added": "added", "section": "section"}[review[0]],
                        review[1]))
    return out


def main():
    rows, report, split_count, whole_count = [], [], 0, 0
    produced = []
    with INPUT.open(encoding="utf-8") as source:
        chunks = [json.loads(line) for line in source]
    known = {c["chunk_id"] for c in chunks}
    reviewed = set()
    for chunk in chunks:
        cid = chunk["chunk_id"]
        lines = chunk["text"].split("\n")
        markers = [i for i, line in enumerate(lines) if MARKER.match(line)]
        if not markers and cid not in PREDECESSOR_REVIEW:
            produced.append(chunk)
            continue
        if chunk["chunk_type"] != "guide" or not SPAN.match(chunk.get("source_span") or ""):
            raise ValueError(f"{cid}: unexpected chunk shape")
        parts = plan_parts(chunk, lines, markers)
        if [line for start, stop, _, _ in parts for line in lines[start:stop]] != lines:
            raise ValueError(f"{cid}: parts do not cover the text")
        if cid in OLD_TEXT_REVIEW or cid in PREDECESSOR_REVIEW:
            reviewed.add(cid)
        if len(parts) == 1:                      # 나누지 않고 청크 전체에 날짜
            _, _, status, note = parts[0]
            produced.append(chunk)
            if status == "new":
                whole_count += 1
                rows.append({"chunk_id": cid, "effective_from": EFFECTIVE, "effective_to": "", "note": note})
            else:
                rows.append({"chunk_id": cid, "effective_from": "", "effective_to": EFFECTIVE,
                             "note": f"개정 전 내용: 2027-01-01에 대체({note})"})
            report.append({"chunk_id": cid, "action": f"whole_{status}", "note": note})
            continue
        split_count += 1
        made = []
        for index, (start, stop, status, note) in enumerate(parts, 1):
            part = dict(chunk)
            part["chunk_id"] = part["source_chunk_id"] = f"{cid}:E{index:03d}"
            part["text"] = "\n".join(lines[start:stop])
            part["source_span"] = sub_span(chunk["source_span"], start, stop)
            if part["chunk_id"] in known:
                raise ValueError(f"id collision: {part['chunk_id']}")
            produced.append(part)
            made.append({"chunk_id": part["chunk_id"], "source_span": part["source_span"],
                         "status": status, "note": note, "first_line": lines[start][:60]})
            if status == "new":
                rows.append({"chunk_id": part["chunk_id"], "effective_from": EFFECTIVE,
                             "effective_to": "", "note": "개정 후 내용: 2027-01-01 시행"})
            elif status == "expires":
                rows.append({"chunk_id": part["chunk_id"], "effective_from": "", "effective_to": EFFECTIVE,
                             "note": f"개정 전 내용: 2027-01-01에 대체({note})"})
        report.append({"chunk_id": cid, "action": "split", "parts": len(parts), "markers": markers,
                       "new_chunks": made})
    missing = (set(OLD_TEXT_REVIEW) | set(PREDECESSOR_REVIEW)) - reviewed
    if missing:
        raise ValueError(f"검토표에 있는데 후보에서 찾지 못한 청크: {sorted(missing)}")
    order = {c["chunk_id"]: i for i, c in enumerate(produced)}
    for section in SECTION_RANGES:
        first, last = order.get(section["first"]), order.get(section["last"])
        if first is None or last is None or first > last:
            raise ValueError(f"section range not found: {section}")
        ids = [c["chunk_id"] for c in produced[first:last + 1]
               if c["document_id"] == section["document_id"]]
        if len(ids) != last - first + 1:
            raise ValueError(f"section range crosses documents: {section}")
        dated = {r["chunk_id"] for r in rows}
        ids = [i for i in ids if i not in dated]   # the revised parts inside the range keep their own date
        starts = section["effect"] == "starts"
        for chunk_id in ids:
            rows.append({"chunk_id": chunk_id, "effective_from": EFFECTIVE if starts else "",
                         "effective_to": "" if starts else EFFECTIVE, "note": section["note"]})
        report.append({"action": "section_range", "effect": section["effect"],
                       "note": section["note"], "chunk_ids": ids})
    seen = set()
    for row in rows:
        if row["chunk_id"] in seen:
            raise ValueError(f"duplicate validity row: {row['chunk_id']}")
        seen.add(row["chunk_id"])
    pending = []
    OUTPUT.write_text("".join(json.dumps(c, ensure_ascii=False, separators=(",", ":")) + "\n"
                              for c in produced), encoding="utf-8", newline="\n")
    with OVERRIDES.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, ["chunk_id", "effective_from", "effective_to",
                                         "validity_verified", "basis", "note", "evidence_url"])
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "validity_verified": "True", "basis": BASIS,
                             "note": f"{row['note']}; {VERIFIED_NOTE}", "evidence_url": EVIDENCE_URL})
    with CURRENT_DATES.open(encoding="utf-8-sig", newline="") as handle:
        current = list(csv.DictReader(handle))
    produced_ids = {c["chunk_id"] for c in produced}
    clash = {r["chunk_id"] for r in current} & {r["chunk_id"] for r in rows}
    gone = [r["chunk_id"] for r in current if r["chunk_id"] not in produced_ids]
    if clash or gone:
        raise ValueError(f"운영 날짜 행과 겹치거나 후보에 없는 ID: {sorted(clash)} {gone}")
    with OVERRIDES.open(encoding="utf-8", newline="") as handle:
        new_rows = list(csv.DictReader(handle))
    with DATES.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, ["chunk_id", "effective_from", "effective_to",
                                         "validity_verified", "basis", "note", "evidence_url"])
        writer.writeheader()
        writer.writerows(current + new_rows)
    summary = {"input_chunks": len(chunks), "output_chunks": len(produced),
               "split_chunks": split_count, "whole_chunk_scheduled": whole_count,
               "validity_rows": len(rows),
               "rows_start_2027": sum(1 for r in rows if r["effective_from"]),
               "rows_end_2027": sum(1 for r in rows if r["effective_to"]),
               "pending_review": len(pending),
               "date_file_rows": len(current) + len(new_rows),
               "output": str(OUTPUT), "overrides": str(OVERRIDES), "date_file": str(DATES)}
    REPORT.write_text(json.dumps({"summary": summary, "details": report, "pending_review": pending},
                                 ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
