"""Check that each CQ07 annex provision row matches its violation code (호 number and 목 letter).

Reads the saved Aura CQ07 export and the local chunk release; never connects to Neo4j.
"""

import csv
import json
import re
from pathlib import Path

from src.data_chunking import chunk_store

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "output/cq_review_2026-12-14/aura_corrected/rcq_07_violation_provision_source.jsonl"
OUTPUT = ROOT / "docs/evidence/cq_aura_review_2026-12-14/cq07_annex_review.csv"
HEAD_RE = re.compile(r"^\s*(\d+)\.\s")
SUB_RE = re.compile(r"^\s*([가-하])\.\s")


def main() -> None:
    rows = [json.loads(line) for line in INPUT.open(encoding="utf-8")]
    annex = [r for r in rows if ":B0" in r["조항ID"]]
    doc = annex[0]["조항ID"].split(":", 1)[0]
    chunks = {}
    for path in [chunk_store.TEXT_PATH, *[p for p in chunk_store.record_paths() if p.stem == doc]]:
        for line in path.open(encoding="utf-8"):
            c = json.loads(line)
            if str(c.get("chunk_id", "")).startswith(doc + ":B001:R"):
                chunks[c["chunk_id"]] = c["text"]
    order = sorted(chunks, key=lambda cid: int(cid.rsplit("R", 1)[1]))
    parent, number_of = None, {}
    for cid in order:                       # 각 행이 속한 호 번호를 앞 행에서 이어받는다
        m = HEAD_RE.match(chunks[cid])
        if m:
            parent = m.group(1)
        number_of[cid] = parent
    out = []
    for r in annex:
        cid, code = r["조항ID"], r["위반코드"]
        text = chunks.get(cid, "")
        num, _, letter = code.partition("-")
        sub = SUB_RE.match(text)
        ok = (number_of.get(cid) == num and
              (sub is not None and sub.group(1) == letter if letter else HEAD_RE.match(text) is not None))
        out.append({"violation_code": code, "provision_id": cid, "annex_item": number_of.get(cid),
                    "annex_subitem": sub.group(1) if sub else "", "match": ok,
                    "text_head": " ".join(text.split())[:80]})
    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=out[0].keys())
        w.writeheader()
        w.writerows(out)
    print(json.dumps({"rows": len(out), "match": sum(o["match"] for o in out), "output": str(OUTPUT)},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
