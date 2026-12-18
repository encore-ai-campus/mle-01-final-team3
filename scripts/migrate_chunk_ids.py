"""평가셋·정답 파일 안의 옛 판 청크 ID 를 새 판 청크 ID 로 바꾼다(짝표: build_version_id_map.py).

- 본문이 같은 짝(match=same)만 바꾼다. 본문이 바뀐 짝(changed)이나 짝이 없는 ID 가 있으면 그 파일은 바꾸지 않고 알린다.
- 문서 ID 만 단독으로 쓰인 곳(sourceRef.documentId 등)은 새 문서 ID 로 바꾼다.
- 파일의 글자 모양(줄바꿈·띄어쓰기·키 순서)은 그대로 두고 ID 글자만 바꾼다.

사용: python scripts/migrate_chunk_ids.py <파일> [...] [--map data/data_evaluation/chunk_id_version_map_2026-12-18.json] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MAP = ROOT / "data/data_evaluation/chunk_id_version_map_2026-12-18.json"


def migrate_text(text: str, table: dict) -> tuple[str, Counter, list[str]]:
    pairs, mapping = table["pairs"], table["map"]
    pattern = re.compile(r"(?<![0-9a-f])(" + "|".join(pairs) + r")((?::[A-Z]+\d+)*)")
    counts, problems = Counter(), []

    def repl(m: re.Match) -> str:
        doc, tail = m.group(1), m.group(2)
        if not tail:
            counts["document_id"] += 1
            return pairs[doc]
        entry = mapping.get(doc + tail)
        if not entry or entry["match"] != "same":
            problems.append(f"{doc + tail}: {entry['match'] if entry else 'unknown'}")
            return m.group(0)
        counts["chunk_id"] += 1
        return entry["new"]

    return pattern.sub(repl, text), counts, problems


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--map", type=Path, default=DEFAULT_MAP)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    table = json.loads(args.map.read_text(encoding="utf-8"))
    for path in args.files:
        raw = path.read_bytes().decode("utf-8")
        new, counts, problems = migrate_text(raw, table)
        if problems:
            print(f"건너뜀 {path}: 바꿀 수 없는 ID {len(problems)}개 {sorted(set(problems))[:5]}")
            continue
        if not args.dry_run and new != raw:
            path.write_bytes(new.encode("utf-8"))
        print(f"{'(시험) ' if args.dry_run else ''}{path}: 청크 ID {counts['chunk_id']}곳, 문서 ID {counts['document_id']}곳")


if __name__ == "__main__":
    main()
