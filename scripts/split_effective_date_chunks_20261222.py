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
REPORT = CANDIDATE / "effective_date_split_report.json"

EFFECTIVE = "2027-01-01"
BASIS = "pdf:기준규격 개정 표시줄 + 부칙 제1조 단서(시행일 2027.1.1.) 2026-12-22"
NEEDS_CHECK = "law.go.kr 원문 대조 전이므로 validity_verified=False"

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

# Chunks holding the text that a marker-first chunk replaces. 3-82 is new, so PG556:S1224
# has no predecessor.
PREDECESSORS = {
    "c6e1f86dbab0f4c7:PG152:S0585": "PG153:S0586(개정후 2-27 3))이 대체하는 개정 전 내용",
    "c6e1f86dbab0f4c7:PG186:S0703": "PG187:S0704(개정후 2-49 3))이 대체하는 개정 전 내용",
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


def main():
    rows, report, pending, split_count, whole_count = [], [], [], 0, 0
    produced = []
    with INPUT.open(encoding="utf-8") as source:
        chunks = [json.loads(line) for line in source]
    known = {c["chunk_id"] for c in chunks}
    for chunk in chunks:
        lines = chunk["text"].split("\n")
        markers = [i for i, line in enumerate(lines) if MARKER.match(line)]
        if not markers:
            produced.append(chunk)
            continue
        if chunk["chunk_type"] != "guide" or not SPAN.match(chunk.get("source_span") or ""):
            raise ValueError(f"{chunk['chunk_id']}: unexpected chunk shape")
        parts = segments(lines, markers, chunk["chunk_id"])
        if [line for start, stop in parts for line in lines[start:stop]] != lines:
            raise ValueError(f"{chunk['chunk_id']}: segments do not cover the text")
        if len(parts) == 1:                      # notice line first: the whole chunk is new text
            whole_count += 1
            produced.append(chunk)
            rows.append({"chunk_id": chunk["chunk_id"], "effective_from": EFFECTIVE,
                         "effective_to": "", "note": "표시줄이 첫 줄: 청크 전체가 2027-01-01 시행 내용"})
            report.append({"chunk_id": chunk["chunk_id"], "action": "whole_chunk_scheduled",
                           "parts": 1, "markers": markers})
            continue
        split_count += 1
        made = []
        for index, (start, stop) in enumerate(parts, 1):
            part = dict(chunk)
            part["chunk_id"] = part["source_chunk_id"] = f"{chunk['chunk_id']}:E{index:03d}"
            part["text"] = "\n".join(lines[start:stop])
            part["source_span"] = sub_span(chunk["source_span"], start, stop)
            if part["chunk_id"] in known:
                raise ValueError(f"id collision: {part['chunk_id']}")
            scheduled = MARKER.match(lines[start]) is not None
            produced.append(part)
            made.append({"chunk_id": part["chunk_id"], "source_span": part["source_span"],
                         "scheduled": scheduled, "first_line": lines[start][:60]})
            if scheduled:
                rows.append({"chunk_id": part["chunk_id"], "effective_from": EFFECTIVE,
                             "effective_to": "", "note": "개정 후 내용: 2027-01-01 시행"})
            else:
                # The marker does not say whether these items are replaced, only added to
                # or renumbered. 신구조문대비표 대조 전에는 종료일을 넣지 않는다.
                pending.append({"chunk_id": part["chunk_id"], "source_span": part["source_span"],
                                "first_line": lines[start][:60],
                                "reason": "개정 전 내용: 대체·추가·번호변경 중 무엇인지 확인 필요"})
        report.append({"chunk_id": chunk["chunk_id"], "action": "split",
                       "parts": len(parts), "markers": markers, "new_chunks": made})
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
    # A notice line that opens a chunk leaves the text it replaces in the chunk above,
    # which therefore carries no marker of its own.
    for chunk_id, note in PREDECESSORS.items():
        if chunk_id not in order:
            raise ValueError(f"predecessor not found: {chunk_id}")
        pending.append({"chunk_id": chunk_id, "source_span": produced[order[chunk_id]]["source_span"],
                        "first_line": produced[order[chunk_id]]["text"].split("\n")[0][:60],
                        "reason": note})
    pending = [p for p in pending if p["chunk_id"] not in seen]
    OUTPUT.write_text("".join(json.dumps(c, ensure_ascii=False, separators=(",", ":")) + "\n"
                              for c in produced), encoding="utf-8", newline="\n")
    with OVERRIDES.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, ["chunk_id", "effective_from", "effective_to",
                                         "validity_verified", "basis", "note", "evidence_url"])
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "validity_verified": "False", "basis": BASIS,
                             "note": f"{row['note']}; {NEEDS_CHECK}", "evidence_url": ""})
    summary = {"input_chunks": len(chunks), "output_chunks": len(produced),
               "split_chunks": split_count, "whole_chunk_scheduled": whole_count,
               "validity_rows": len(rows),
               "rows_start_2027": sum(1 for r in rows if r["effective_from"]),
               "rows_end_2027": sum(1 for r in rows if r["effective_to"]),
               "pending_review": len(pending),
               "output": str(OUTPUT), "overrides": str(OVERRIDES)}
    REPORT.write_text(json.dumps({"summary": summary, "details": report, "pending_review": pending},
                                 ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
