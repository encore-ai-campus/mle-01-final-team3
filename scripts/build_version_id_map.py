"""법령 새 판 교체에 따른 청크 번호 짝표(옛 청크 ID → 새 청크 ID)를 만든다.

조·조의·항·호·목 위치가 같은 청크끼리 짝짓는다. 옛 판(Open API)과 새 판(본문 화면 파서)은
'항 없이 바로 오는 호'를 다르게 적는다(옛: 제1항 아래, 새: 조 바로 아래). 그 경우 항 1 ↔ 항 없음으로 한 번 더 찾는다.
본문이 같으면 match="same", 다르면 "changed"(사람 확인 필요), 짝이 없으면 "none".
비교 규칙(따옴표·날짜 띄어쓰기·<개정> 표시 무시)은 compare_law_versions.norm 과 같다.

사용: python scripts/build_version_id_map.py --out data/data_evaluation/chunk_id_version_map_2026-12-18.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.compare_law_versions import key, label, norm  # noqa: E402
from src.data_chunking import chunk_store as CS  # noqa: E402

# 옛 판 → 새 판 (2026-12-18 국가법령정보센터 대조, docs/experiments/문서_출처_최신성_무결성_검증_2026-12-18.md)
PAIRS = {
    "7d237411cc7cb62e": "91ecaf0c8f7a4dda",  # 식품 등의 표시ㆍ광고에 관한 법률 제20826호 → 제21707호
    "e106ae6d4dc75efa": "b218b80df5a2845b",  # 방문판매 등에 관한 법률 시행령 제36416호 → 제36900호
    "7bef278a65d4e45a": "295c2954a9ca1824",  # 방문판매 등에 관한 법률 시행규칙 제2101호 → 제2179호
    "caa14f8565f4921f": "7d220f707bc9e05e",  # 기능성 표시·광고 규정 제2023-20호(PDF 쪽 청크) → 제2024-62호
}


def load(doc_ids: set[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {d: [] for d in doc_ids}
    with CS.TEXT_PATH.open(encoding="utf-8") as fh:
        for line in fh:
            c = json.loads(line)
            if c["document_id"] in out:
                out[c["document_id"]].append(c)
    return out


def build() -> dict:
    chunks = load(set(PAIRS) | set(PAIRS.values()))
    mapping, summary = {}, {}
    for old_doc, new_doc in PAIRS.items():
        new_by_key = {key(c): c for c in chunks[new_doc] if c.get("article") is not None}
        counts = {"same": 0, "changed": 0, "none": 0}
        for c in chunks[old_doc]:
            entry = {"new": None, "match": "none", "where": None, "old_document_id": old_doc, "new_document_id": new_doc}
            if c.get("article") is not None and c["chunk_type"] in ("article", "paragraph", "item", "subitem"):
                k = key(c)
                hit = new_by_key.get(k)
                if hit is None and k[2] in (None, 1) and k[3] is not None:   # 항 1 ↔ 항 없음
                    hit = new_by_key.get((k[0], k[1], None if k[2] == 1 else 1, *k[3:]))
                if hit is not None:
                    entry.update(new=hit["chunk_id"], where=label(k),
                                 match="same" if norm(c.get("text")) == norm(hit.get("text")) else "changed")
            counts[entry["match"]] += 1
            mapping[c["chunk_id"]] = entry
        summary[old_doc] = {"new_document_id": new_doc, **counts}
    return {"description": "옛 판 청크 ID → 새 판 청크 ID. match: same(본문 같음)/changed(본문 바뀜, 확인 필요)/none(짝 없음: 별표·쪽 단위 청크 등)",
            "created": "2026-12-18", "pairs": PAIRS, "summary": summary, "map": mapping}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "data/data_evaluation/chunk_id_version_map_2026-12-18.json")
    args = ap.parse_args()
    result = build()
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
