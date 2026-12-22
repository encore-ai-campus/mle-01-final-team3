"""Build a review-only text chunk candidate from the agreed deterministic edits."""

import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "tmp/chunking_candidate_20261222/source_text_chunks.jsonl"
OUTPUT = ROOT / "tmp/chunking_candidate_20261222/text_chunks.jsonl"
POSITIONS = ROOT / "docs/데이터/청크_인용위치_94개_수정후보_20261222.csv"
AUDIT = ROOT / "docs/데이터/청크_위치점검_20261222.csv"
OLD = "DOC_표시·광고의 공정화에 관한 법:A009"
BOUNDS = [0, 163, 917, 2002, 3440, 4076, 4860, 5942, 7212, 8597, 9868, 10667, 10809]
LABELS = ["I. 목적", "Ⅱ. 정의 1–4", "Ⅱ. 정의 5", "Ⅱ. 정의 6–7", "Ⅲ. 과징금 부과 여부 결정 기준",
          "Ⅳ. 산정 기준 1", "Ⅳ. 산정 기준 2", "Ⅳ. 산정 기준 3", "Ⅳ. 산정 기준 4 가. 1)",
          "Ⅳ. 산정 기준 4 가. 2)–4)", "Ⅳ. 산정 기준 4 나–마", "Ⅴ. 재검토 기한"]


# 조문으로 잘못 분류된 청크(2026-12-22 검토). 쪽 기반 문서에서 다른 조항을 가리키는 문장이 쪽·줄에서 끊겨
# "제N조제M항…"·"제N조제M호…"로 시작하는 청크가 되면 그 문서 자체의 제N조로 기록됐다. 조항 색인에서
# "건강기능식품의 기준 및 규격 제3조" 같은 인용이 이 문장으로 풀렸다. 실제 조문은 "제N조(제목)"으로 시작한다.
# 앞 청크에서 이어지는 문장이므로 앞 청크가 부칙이면 그 부칙으로, 아니면 guide 로 바꾼다.
# 본문 범위는 그대로이므로 ID는 유지한다(합의서 8절). 29개: 검색에 쓰는 문서 13개, 검색 제외 문서 2개의 16개.
NOT_OWN_ARTICLE = re.compile(r"^제\s*\d+\s*조(의\s*\d+)?\s*제\s*\d+\s*(항|호)")
NOT_OWN_ARTICLE_COUNT = 29


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def main():
    position_rows = read_csv(POSITIONS)
    positions = {r["chunk_id"]: r for r in position_rows}
    assert len(positions) == 94
    paragraph_ids = {r["chunk_id"] for r in read_csv(AUDIT)
                     if r["문제"] == "원문에 없는 항 번호가 필드에 남음"}
    assert len(paragraph_ids) == 72
    addendum_ids = {r["chunk_id"] for r in read_csv(AUDIT)
                    if r["문제"] == "부칙 조문이 본문 조문처럼 기록됨"}
    addendum_ids -= {"d7d6aa742889bf9d:PG002:S0010", "8beddd917de081dd:PG001:S0010"}
    addendum_ids |= {"c6e1f86dbab0f4c7:PG007:S0016", "c6e1f86dbab0f4c7:PG010:S0028",
                     "c6e1f86dbab0f4c7:PG011:S0032"}
    assert len(addendum_ids) == 154
    newly_found = {
        "c6e1f86dbab0f4c7": ["PG009:S0024", "PG013:S0042", "PG014:S0045", "PG016:S0055", "PG024:S0087"],
        "caa14f8565f4921f": ["PG008:S0035", "PG008:S0036", "PG008:S0037", "PG008:S0038",
                             "PG008:S0039", "PG008:S0041", "PG008:S0042", "PG009:S0044",
                             "PG009:S0045", "PG009:S0046", "PG009:S0047"],
        "e5b90c83fe342dd5": ["PG010:S0029", "PG010:S0030", "PG010:S0031"],
    }
    addendum_ids |= {f"{doc}:{suffix}" for doc, suffixes in newly_found.items() for suffix in suffixes}
    assert len(addendum_ids) == 173
    branch_items = {}
    with INPUT.open(encoding="utf-8") as source:
        for line in source:
            rec = json.loads(line)
            match = re.match(r"^(\d+)의(\d+)\.", rec["text"]) if rec["chunk_type"] == "item" else None
            if match:
                branch_items[rec["chunk_id"]] = int(match.group(2))
    assert len(branch_items) == 136
    seen_positions, seen_paragraphs, seen_addenda = set(), set(), set()
    counts = {"position": 0, "item_sub": 0, "item_sub_child": 0, "paragraph": 0, "paragraph_child": 0, "addendum": 0,
              "not_own_article": 0, "split": 0}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    previous = None
    with INPUT.open(encoding="utf-8") as source, OUTPUT.open("w", encoding="utf-8", newline="\n") as target:
        for line in source:
            row = json.loads(line)
            cid = row["chunk_id"]
            if cid in positions:
                proposed = positions[cid]
                assert row["source_span"] == proposed["현재_source_span"], cid
                assert row["text"].replace("\n", " ")[:100] == proposed["본문_앞부분"], cid
                row["source_span"] = proposed["수정_source_span"]
                seen_positions.add(cid)
                counts["position"] += 1
            if row.get("chunk_type") == "item":
                match = re.match(r"^(\d+)의(\d+)\.", row["text"])
                if match:
                    assert row.get("item") == int(match.group(1)), cid
                    row["item_sub"] = int(match.group(2))
                    counts["item_sub"] += 1
            if row.get("parent_id") in branch_items:
                row["item_sub"] = branch_items[row["parent_id"]]
                counts["item_sub_child"] += 1
            if cid in paragraph_ids:
                assert row.get("paragraph") == 1, cid
                row["paragraph"] = None
                seen_paragraphs.add(cid)
                counts["paragraph"] += 1
            if row.get("parent_id") in paragraph_ids:
                # 항 없이 바로 호가 오는 조문의 목(예: 건강기능식품법 시행규칙 제29조의7제1호다목).
                # 호에서 항 번호를 비웠으면 그 아래 목에서도 비우고 인용 위치의 '제1항'도 뺀다.
                assert row.get("paragraph") == 1 and " 제1항 " in row["source_span"], cid
                row["paragraph"] = None
                row["source_span"] = row["source_span"].replace(" 제1항 ", " ", 1)
                counts["paragraph_child"] += 1
            if cid in addendum_ids:
                match = re.match(r"^제\s*(\d+)\s*조", row["text"])
                assert match and row["chunk_type"] == "article", cid
                row["chunk_type"] = "addendum"
                row["article"] = None
                row["provision_label"] = f"부칙 제{match.group(1)}조"
                seen_addenda.add(cid)
                counts["addendum"] += 1
            if (":PG" in cid and row["chunk_type"] in ("article", "paragraph", "item", "subitem")
                    and NOT_OWN_ARTICLE.match(row["text"])):
                after_addendum = (previous is not None and previous["document_id"] == row["document_id"]
                                  and previous["chunk_type"] == "addendum")
                row["chunk_type"] = "addendum" if after_addendum else "guide"
                row["article"] = row["article_sub"] = row["paragraph"] = row["item"] = row["subitem"] = None
                if after_addendum:
                    row["provision_label"] = previous.get("provision_label")
                counts["not_own_article"] += 1
            previous = row
            if cid == OLD:
                assert len(row["text"]) == BOUNDS[-1]
                old_text = row["text"]
                for n, (start, end) in enumerate(zip(BOUNDS, BOUNDS[1:]), 1):
                    part = dict(row)
                    part["chunk_id"] = f"{row['document_id']}:SEC{n:03d}"
                    part["source_chunk_id"] = part["chunk_id"]
                    part["chunk_type"] = "guide"
                    part["text"] = old_text[start:end]
                    part["parent_id"] = None
                    part["article"] = part["paragraph"] = part["item"] = part["subitem"] = None
                    part["source_span"] = f"{LABELS[n-1]} / chars [{start},{end})"
                    part["source_offset_start"] = start
                    part["source_offset_end"] = end
                    assert len(part["text"]) <= 1500
                    target.write(json.dumps(part, ensure_ascii=False, separators=(",", ":")) + "\n")
                counts["split"] += 1
            else:
                target.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    assert seen_positions == set(positions)
    assert seen_paragraphs == paragraph_ids
    assert seen_addenda == addendum_ids
    assert counts == {"position": 94, "item_sub": 136, "item_sub_child": 3,
                      "paragraph": 72, "paragraph_child": 8, "addendum": 173,
                      "not_own_article": NOT_OWN_ARTICLE_COUNT,
                      "split": 1}, counts
    print(json.dumps({"output": str(OUTPUT), "counts": counts}, ensure_ascii=False))


if __name__ == "__main__":
    main()
