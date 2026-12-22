"""후보 청크의 상위 연결과 조항 이름 인용 위치를 조항 값으로 대조한다.

원문 재생성 단계(prepare_source_text_candidate)는 본문만 원문에서 다시 만들고 parent_id·source_span 은
현재 값을 복사한다. 그래서 재생성 비교만으로는 이 두 값이 맞는지 알 수 없다. 여기서는
청크 자신의 조·조의·항·호·호의·목 값으로 독립적으로 확인한다.

1. 상위 연결: 조항 청크(article·paragraph·item·subitem)의 부모가 조항 청크이고, 부모 수준까지의
   조항 값이 같고, 자식이 부모보다 한 수준 이상 깊은가. ID 모양은 보지 않는다(:V 꼬리표는 ID가
   겹칠 때만 붙으므로 부모 ID가 자식 ID의 앞부분이 아닐 수 있다).
2. 조항 이름 인용 위치: 'page N, lines A-B' 가 아닌 source_span 이 조항 값으로 만든 이름과 같은가.
   표기 차이(가목↔1목, 제5의2호↔제5호의2)는 같은 것으로 본다.

쪽·줄 인용 위치는 src/data_chunking/verify_chunking_release.py 가 원문 줄과 대조한다.

사용:
  python scripts/audit_parent_spans_20261222.py [후보 청크 경로]
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "tmp" / "chunking_candidate_20261222" / "text_chunks_dated.jsonl"
OUTPUT = ROOT / "tmp" / "chunking_candidate_20261222" / "parent_span_audit.json"
LEVEL_TYPES = {"article", "paragraph", "item", "subitem"}
FIELDS = ["article", "article_sub", "paragraph", "item", "item_sub", "subitem"]
KEYS_BY_LEVEL = {1: 2, 2: 3, 3: 5, 4: 6}
# 목 번호: 가~하(1~14) 다음은 거·너·더…(15~)
GANADA = "가나다라마바사아자차카타파하거너더러머버서어저처커터퍼허"


def level(chunk: dict) -> int:
    for n, key in ((4, "subitem"), (3, "item"), (2, "paragraph"), (1, "article")):
        if chunk.get(key) not in (None, ""):
            return n
    return 0


def label(chunk: dict) -> str:
    out = f"제{chunk['article']}조" + (f"의{chunk['article_sub']}" if chunk.get("article_sub") else "")
    if chunk.get("paragraph"):
        out += f" 제{chunk['paragraph']}항"
    if chunk.get("item"):
        out += f" 제{chunk['item']}호" + (f"의{chunk['item_sub']}" if chunk.get("item_sub") else "")
    if chunk.get("subitem"):
        out += f" {chunk['subitem']}목"
    return out


def canonical(span: str) -> str:
    span = re.sub(r"제(\d+)의(\d+)호", r"제\1호의\2", span)
    return re.sub(rf" ([{GANADA}])(목)?$", lambda m: f" {GANADA.index(m.group(1)) + 1}목", span)


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else CANDIDATE
    chunks = [json.loads(line) for line in path.open(encoding="utf-8")]
    by_id = {c["chunk_id"]: c for c in chunks}

    parent_stats, parent_problems = Counter(), []
    for chunk in chunks:
        parent_id = chunk.get("parent_id")
        if not parent_id or chunk["chunk_type"] not in LEVEL_TYPES:
            continue
        parent = by_id.get(parent_id)
        if parent is None or parent["chunk_type"] not in LEVEL_TYPES or level(parent) == 0:
            parent_stats["problem"] += 1
            parent_problems.append({"chunk_id": chunk["chunk_id"], "parent_id": parent_id, "why": "부모가 조항 청크가 아님"})
            continue
        keys = FIELDS[:KEYS_BY_LEVEL[level(parent)]]
        same = all(str(chunk.get(k) or "") == str(parent.get(k) or "") for k in keys)
        if same and level(chunk) > level(parent):
            parent_stats["ok"] += 1
        else:
            parent_stats["problem"] += 1
            parent_problems.append({"chunk_id": chunk["chunk_id"], "parent_id": parent_id,
                                    "chunk": {k: chunk.get(k) for k in FIELDS},
                                    "parent": {k: parent.get(k) for k in FIELDS}})

    span_stats, span_problems = Counter(), []
    for chunk in chunks:
        span = str(chunk.get("source_span") or "")
        if chunk["chunk_type"] not in LEVEL_TYPES or span.startswith("page") or chunk.get("article") in (None, ""):
            continue
        expected = label(chunk)
        if span == expected:
            span_stats["same"] += 1
        elif canonical(span) == expected:
            span_stats["notation_only"] += 1
        else:
            span_stats["problem"] += 1
            span_problems.append({"chunk_id": chunk["chunk_id"], "source_span": span, "expected": expected})

    summary = {"candidate": str(path), "parent_ok": parent_stats["ok"], "parent_problem": parent_stats["problem"],
               "span_same": span_stats["same"], "span_notation_only": span_stats["notation_only"],
               "span_problem": span_stats["problem"]}
    OUTPUT.write_text(json.dumps({"summary": summary, "parent_problems": parent_problems,
                                  "span_problems": span_problems}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    for row in (parent_problems + span_problems)[:20]:
        print(" ", row)
    return 1 if parent_stats["problem"] or span_stats["problem"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
