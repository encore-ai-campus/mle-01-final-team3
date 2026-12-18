"""옛 판 청크(코퍼스)와 새 판 구조 JSON 을 조·항·호·목 위치로 맞춰 바뀐 글자를 보여 준다.

따옴표 모양(" “ ”), 날짜 띄어쓰기, <개정 …>·[본조신설 …] 같은 표시는 무시하고 본문만 비교한다.

사용: python scripts/compare_law_versions.py <옛 document_id> <새 판 JSON 경로> [--out 결과.json]
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.data_chunking import chunk_store as CS  # noqa: E402
from src.data_chunking import law_pdf_parser as LP  # noqa: E402

QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})


def norm(text: str | None) -> str:
    s = (text or "").translate(QUOTES)
    s = re.sub(r"<[^>]*>", "", s)
    s = re.sub(r"\[[^\]]*(?:개정|신설|본조|전문|제목)[^\]]*\]", "", s)
    return re.sub(r"\s+", "", s)


def key(c: dict) -> tuple:
    return (c.get("article"), c.get("article_sub") or None, c.get("paragraph"), c.get("item"), c.get("subitem"),
            c["chunk_type"])


def label(k: tuple) -> str:
    a, ab, p, i, m, _ = k
    s = f"제{a}조" + (f"의{ab}" if ab else "")
    s += f" 제{p}항" if p else ""
    s += f" 제{i}호" if i else ""
    s += f" {LP.HANGUL_ORDER[m - 1]}목" if m else ""
    return s


def compare(old_doc: str, new_path: Path) -> dict:
    needle = f'"document_id":"{old_doc}"'
    with CS.TEXT_PATH.open(encoding="utf-8") as fh:
        old = [json.loads(line) for line in fh if needle in line]
    new = LP.chunks(json.loads(new_path.read_text(encoding="utf-8")), "NEW", str(new_path))
    O, N = {key(c): c for c in old}, {key(c): c for c in new}
    changed = []
    for k in sorted(set(O) & set(N), key=str):
        a, b = norm(O[k]["text"]), norm(N[k]["text"])
        if a != b:
            ops = difflib.SequenceMatcher(None, a, b).get_opcodes()
            changed.append({"where": label(k), "old_chunk_id": O[k]["chunk_id"],
                            "edits": [[a[i1:i2], b[j1:j2]] for t, i1, i2, j1, j2 in ops if t != "equal"][:6],
                            "old": O[k]["text"], "new": N[k]["text"]})
    return {"old_document_id": old_doc, "new_path": str(new_path), "old_chunks": len(old), "new_chunks": len(new),
            "same": len(set(O) & set(N)) - len(changed), "changed": changed,
            "only_old": [{"where": label(k), "chunk_id": O[k]["chunk_id"], "text": O[k]["text"]} for k in sorted(set(O) - set(N), key=str)],
            "only_new": [{"where": label(k), "text": N[k]["text"]} for k in sorted(set(N) - set(O), key=str)]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old_doc")
    ap.add_argument("new_path", type=Path)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    result = compare(args.old_doc, args.new_path)
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"옛 {result['old_chunks']} · 새 {result['new_chunks']} · 같음 {result['same']} · 바뀜 {len(result['changed'])}"
          f" · 옛 판에만 {len(result['only_old'])} · 새 판에만 {len(result['only_new'])}")
    for c in result["changed"]:
        print("바뀜", c["where"], c["edits"][:3])
    for c in result["only_old"]:
        print("옛 판에만", c["where"], c["text"][:80])
    for c in result["only_new"]:
        print("새 판에만", c["where"], c["text"][:80])


if __name__ == "__main__":
    main()
