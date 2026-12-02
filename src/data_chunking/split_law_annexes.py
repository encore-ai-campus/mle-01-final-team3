"""법령 별표 청크를 행 단위로 나눈다(고시 별표와 같은 규칙).

배경: 국가법령정보센터 법령 JSON 의 별표는 별표 하나가 청크 하나(`{doc}:B001`)로 들어가 있어
최대 13만 자였다. 고시(행정규칙) 별표는 이미 reconcile_chunking_release.rebuild_admin_table 로
'부모(별표 전체) + 행 청크'로 나눠져 있으므로 법령 별표에도 같은 규칙을 적용한다.

규칙
- 부모 청크는 그대로 두고 `table_role="parent"` 를 붙인다(별표 전체 원문 보존, 검색 색인에서는 제외).
- 행 청크 `{부모 ID}:R001…`: 원본 별표 줄을 순서대로 모으다가 호(`1.`)·목(`가.`)이 시작되거나 표 구분선
  (`├` 등)을 만나거나 1,500자를 넘으면 끊는다. 본문은 원본 줄을 줄바꿈으로 이은 것(고시 행과 같다).
- 행이 호·목으로 시작하면 별표 안 위치를 `annex_no`(별표 번호)·`annex_item`(호, 예 "3"·"3의2")·
  `annex_subitem`(목 글자)로 남긴다. 번호가 순서대로 이어질 때만 붙이고, `비고` 이후는 붙이지 않는다
  (비고의 1. 2. 를 호로 오인하지 않기 위해).
- 같은 내용 문서가 두 번 들어 있으면(파일명이 잘못 붙은 사본, 같은 판을 법령 API·PDF 로 두 번 받은 경우)
  사본 쪽 청크를 뺀다: DUPLICATE_DOCS. 다른 판(과거·현행·시행예정)은 중복이 아니므로 남긴다.

사용:
  python -m src.data_chunking.split_law_annexes            # 적용(멱등)
  python -m src.data_chunking.split_law_annexes --check    # 원문 줄 커버리지만 검사
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.data_chunking import chunk_store as CS  # noqa: E402
from src.data_chunking.law_positions import normalize_positions

MAX_ROW_CHARS = 1500
SECTION_RE = re.compile(r"^\s*(?:\d+(?:의\d+)?\.|[가나다라마바사아자차카타파하]\.)")
ITEM_RE = re.compile(r"^\s*(\d+)(?:의(\d+))?\.")
SUB_RE = re.compile(r"^\s*([가나다라마바사아자차카타파하])\.")
NOTE_RE = re.compile(r"^\s*(?:※\s*)?비\s*고")
SEPARATORS = ("├", "┠", "┝", "└", "┗", "╞", "╟")
HANGUL_ORDER = "가나다라마바사아자차카타파하"

# 같은 내용의 사본 → 남길 원본.
DUPLICATE_DOCS = {
    # 파일명은 '친환경농어업 … 법률'이지만 내용은 농림축산식품부 소관 시행규칙이다.
    "df71ee26b065bf5b": "296150b7d07cdce2",
    # 같은 판의 PDF(국가법령정보센터 인쇄본) 사본 → 법령 API 판을 남긴다. 조문 본문이 같고,
    # PDF 쪽에만 있는 것은 부칙·머리말뿐이다(코퍼스는 부칙을 청크로 만들지 않는다).
    "c171926547d88962": "2462dada5452960e",  # 어린이 식생활안전관리 특별법 법률 제19622호
    "daeaaa1caba60934": "41d87c15dc0db197",  # 같은 법 시행령 대통령령 제36292호
    "cbfc8683ba236d34": "bc579008458506dd",  # 식품등의 부당한 표시 또는 광고의 내용 기준 제2025-79호(OCR 손상)
}


def annex_lines(annex: dict) -> list[str]:
    return [str(line) for group in annex.get("별표내용", [])
            for line in (group if isinstance(group, list) else [group])]


def _annexes(source_path: str) -> list[dict] | None:
    data = json.loads((ROOT / source_path).read_text(encoding="utf-8"))
    if "법령" not in data:
        return None
    units = data["법령"].get("별표", {}).get("별표단위", [])
    return units if isinstance(units, list) else [units]


def annex_rows(parent: dict, annex: dict) -> list[dict]:
    """부모 별표 청크 + 원본 별표 → 행 청크 목록."""
    raw = [(n, line) for n, line in enumerate(annex_lines(annex), 1) if line.strip()]
    annex_no = int(str(annex.get("별표번호", "0")).lstrip("0") or 0) or None
    rows, group = [], []
    state = {"item": 0, "item_label": None, "sub": 0, "note": False}

    def label(first_line: str) -> dict:
        if NOTE_RE.match(first_line):
            state["note"] = True
        if state["note"]:
            return {}
        if (m := ITEM_RE.match(first_line)):
            no, branch = int(m.group(1)), m.group(2)
            if (branch and no == state["item"]) or (not branch and no == state["item"] + 1):
                state.update(item=no, item_label=f"{no}" + (f"의{branch}" if branch else ""), sub=0)
                return {"annex_item": state["item_label"]}
            return {}
        if (m := SUB_RE.match(first_line)) and state["item_label"]:
            idx = HANGUL_ORDER.index(m.group(1)) + 1
            if idx == state["sub"] + 1:
                state["sub"] = idx
                return {"annex_item": state["item_label"], "annex_subitem": m.group(1)}
        return {}

    def flush():
        nonlocal group
        if not group:
            return
        row = {k: parent[k] for k in parent if k not in ("table_role",)}
        cid = f"{parent['chunk_id']}:R{len(rows) + 1:03d}"
        row.update(chunk_id=cid, source_chunk_id=cid, parent_id=parent["chunk_id"],
                   text="\n".join(t for _, t in group).strip(),
                   source_span=f"{parent['source_span']} / 원본 줄 {group[0][0]}-{group[-1][0]}",
                   table_role="row", annex_no=annex_no)
        row.update(label(group[0][1]))
        rows.append(row)
        group = []

    for n, line in raw:
        starts = SECTION_RE.match(line) or NOTE_RE.match(line)
        sep = line.lstrip().startswith(SEPARATORS)
        if group and (starts or sep or sum(len(t) + 1 for _, t in group) + len(line) > MAX_ROW_CHARS):
            flush()
        group.append((n, line))
    flush()
    return [r for r in rows if r["text"]]


def build(rows_in: list[dict]) -> tuple[list[dict], dict]:
    """텍스트 청크 목록 → 별표 행이 추가된 목록과 통계."""
    stats = Counter()
    annex_cache: dict[str, list[dict] | None] = {}
    out: list[dict] = []
    for r in normalize_positions(rows_in):
        if r["document_id"] in DUPLICATE_DOCS:
            stats["duplicate_chunks_removed"] += 1
            continue
        if r.get("table_role") == "row" and r["chunk_type"] == "appendix":
            continue                                   # 재실행: 이전에 만든 행은 다시 만든다
        if r["chunk_type"] != "appendix" or ":B" not in r["chunk_id"] or r["chunk_id"].count(":") != 1:
            out.append(r)
            continue
        if r["source_path"] not in annex_cache:
            annex_cache[r["source_path"]] = _annexes(r["source_path"])
        annexes = annex_cache[r["source_path"]]
        if not annexes:
            out.append(r)
            continue
        idx = int(r["chunk_id"].rsplit(":B", 1)[1]) - 1
        annex = annexes[idx] if 0 <= idx < len(annexes) else None
        title = str(annex.get("별표제목", "")).strip() if annex else ""
        if annex is None or (title and not r["text"].startswith(title)):
            stats["parent_mismatch"] += 1
            out.append(r)
            continue
        parent = dict(r, table_role="parent")
        out.append(parent)
        new_rows = annex_rows(parent, annex)
        out.extend(new_rows)
        stats["parents"] += 1
        stats["rows"] += len(new_rows)
        stats["labeled_rows"] += sum(1 for x in new_rows if x.get("annex_item"))
    return out, dict(stats)


def check_coverage(rows: list[dict]) -> list[str]:
    """부모마다 행 본문 줄 == 원본 별표의 빈 줄 아닌 줄(순서 포함)."""
    by_parent: dict[str, list[dict]] = {}
    parents = {}
    for r in rows:
        if r.get("table_role") == "parent" and r["chunk_type"] == "appendix":
            parents[r["chunk_id"]] = r
        elif r.get("table_role") == "row" and r["chunk_type"] == "appendix":
            by_parent.setdefault(r["parent_id"], []).append(r)
    problems = []
    cache: dict[str, list[dict] | None] = {}
    for pid, parent in parents.items():
        if parent["source_path"] not in cache:
            cache[parent["source_path"]] = _annexes(parent["source_path"])
        annex = cache[parent["source_path"]][int(pid.rsplit(":B", 1)[1]) - 1]
        expected = [line.strip() for line in annex_lines(annex) if line.strip()]
        actual = [line.strip() for c in sorted(by_parent.get(pid, []), key=lambda x: x["chunk_id"])
                  for line in c["text"].splitlines() if line.strip()]
        if expected != actual:
            problems.append(pid)
    return problems


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="적용하지 않고 현재 파일의 커버리지만 검사")
    args = ap.parse_args()
    rows = [json.loads(line) for line in CS.TEXT_PATH.open(encoding="utf-8")]
    if args.check:
        problems = check_coverage(rows)
        print("OK" if not problems else f"커버리지 불일치 {len(problems)}: {problems[:10]}")
        raise SystemExit(1 if problems else 0)
    out, stats = build(rows)
    problems = check_coverage(out)
    if problems:
        raise SystemExit(f"커버리지 불일치로 중단(파일 안 바꿈): {problems[:10]}")
    tmp = CS.TEXT_PATH.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        for r in out:
            fh.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    tmp.replace(CS.TEXT_PATH)
    from src.data_chunking import add_law_documents as ALD
    ALD._refresh_manifest_text_part()
    from src.data_extraction import provision_index as PI
    PI.build()
    longest = max((len(r["text"]), r["chunk_id"]) for r in out
                  if r.get("table_role") != "parent")
    print(json.dumps({**stats, "chunks_before": len(rows), "chunks_after": len(out),
                      "longest_non_parent": longest}, ensure_ascii=False))


if __name__ == "__main__":
    main()
