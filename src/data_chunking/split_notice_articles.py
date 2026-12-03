"""고시 조문 청크를 호·목 단위로 나눈다(법령 조문과 같은 ID 규칙).

배경: 「식품등의 부당한 표시 또는 광고의 내용 기준」(bc579008458506dd) 제2조는 원문 JSON 에서
줄바꿈 없는 문자열 하나라서 조 하나가 5,126자 청크 하나였다. 검색 모델 입력(최대 1,024 토큰)과
판정 프롬프트 근거 예산을 넘고, 제3호 아래 17개 목이 한 덩어리라 목 단위로 찾을 수 없었다.

규칙(reconcile_chunking_release.chunk_additional_law 와 같은 ID·필드)
- 조 청크 `{doc}:A002` 는 ID 를 유지하고 본문을 조 머리(제목 + "다음 각 호와 같다.")로 줄인다.
- 호 청크 `{doc}:A002:I00N`(chunk_type item): 호 머리글(목 앞까지). 항이 없으므로 P 단계 없이 바로 I.
- 목 청크 `{doc}:A002:I00N:M00K`(chunk_type subitem): 목 본문 전체(목 아래 1) 2) 3), (예시) 포함).
- source_span "제2조 제3호", "제2조 제3호 가" (팀 청커와 같은 표기).
- 원문은 줄바꿈이 없어 번호를 '순서대로 다음에 올 번호'로만 찾는다(호 "N. ", 목 "가. " 다음 "나. " …).
  조 머리 + 호 머리 + 목 본문을 이으면 원문 조문과 한 글자도 다르지 않아야 하며, 아니면 파일을 안 바꾼다.

다른 ID 는 바꾸지 않는다. 바뀌는 것은 A002 본문(축소)과 새 자식 청크 추가뿐이다.

사용:
  python -m src.data_chunking.split_notice_articles            # 적용(멱등)
  python -m src.data_chunking.split_notice_articles --dry-run  # 나눌 결과만 출력
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.data_chunking import chunk_store as CS  # noqa: E402

HANGUL_ORDER = "가나다라마바사아자차카타파하거너더러머버서어저처커터퍼허"

# 나눌 조문: (조 청크 ID, 원문 조문내용 안 위치, 호 수, 호마다 목 수)
TARGETS = {
    "bc579008458506dd:A002": {"article_index": 1, "items": [1, 1, 17, 2, 2, 2]},
}


def _source_article(row: dict, index: int) -> str:
    data = json.loads((ROOT / row["source_path"]).read_text(encoding="utf-8"))
    return str(data["AdmRulService"]["조문내용"][index])


def _find_sequence(text: str, markers: list[str], start: int = 0) -> list[int]:
    """markers 를 순서대로 찾아 시작 위치 목록을 돌려준다(못 찾으면 ValueError)."""
    pos, out = start, []
    for marker in markers:
        found = text.find(marker, pos)
        if found < 0:
            raise ValueError(f"번호 {marker!r} 를 {pos} 이후에서 못 찾음")
        out.append(found)
        pos = found + len(marker)
    return out


def split_article(text: str, sub_counts: list[int]) -> tuple[str, list[dict]]:
    """조문 원문 → (조 머리, [{item, head, subs:[(글자, 본문)]}])."""
    item_starts = _find_sequence(text, [f"{n}. " for n in range(1, len(sub_counts) + 1)])
    head = text[:item_starts[0]]
    items = []
    for n, (begin, count) in enumerate(zip(item_starts, sub_counts), 1):
        end = item_starts[n] if n < len(item_starts) else len(text)
        body = text[begin:end]
        letters = HANGUL_ORDER[:count]
        sub_starts = _find_sequence(body, [f"{ch}. " for ch in letters])
        subs = [(ch, body[s:(sub_starts[k + 1] if k + 1 < count else len(body))])
                for k, (ch, s) in enumerate(zip(letters, sub_starts))]
        items.append({"item": n, "head": body[:sub_starts[0]], "subs": subs})
    rebuilt = head + "".join(it["head"] + "".join(t for _, t in it["subs"]) for it in items)
    if rebuilt != text:
        raise ValueError("조 머리 + 호 + 목 을 이은 결과가 원문과 다름")
    return head, items


def child_rows(article: dict, items: list[dict]) -> list[dict]:
    base = {k: article[k] for k in ("document_id", "source_path", "source_id", "source_page",
                                    "article", "article_sub")}
    alabel = f"제{article['article']}조" + (f"의{article['article_sub']}" if article.get("article_sub") else "")
    rows = []
    for it in items:
        item_id = f"{article['chunk_id']}:I{it['item']:03d}"
        span = f"{alabel} 제{it['item']}호"
        rows.append({**base, "chunk_id": item_id, "source_chunk_id": item_id,
                     "parent_id": article["chunk_id"], "chunk_type": "item",
                     "text": it["head"].strip(), "source_span": span,
                     "paragraph": None, "item": it["item"], "subitem": None})
        for k, (letter, body) in enumerate(it["subs"], 1):
            sub_id = f"{item_id}:M{k:03d}"
            rows.append({**base, "chunk_id": sub_id, "source_chunk_id": sub_id,
                         "parent_id": item_id, "chunk_type": "subitem",
                         "text": body.strip(), "source_span": f"{span} {letter}",
                         "paragraph": None, "item": it["item"], "subitem": k})
    return rows


def build(rows_in: list[dict]) -> tuple[list[dict], dict]:
    out, report = [], {}
    for r in rows_in:
        if any(r["chunk_id"].startswith(t + ":") for t in TARGETS):
            continue                                   # 재실행: 이전에 만든 자식은 다시 만든다
        if r["chunk_id"] not in TARGETS:
            out.append(r)
            continue
        spec = TARGETS[r["chunk_id"]]
        source = _source_article(r, spec["article_index"])
        if not source.startswith(f"제{r['article']}조"):
            raise ValueError(f"{r['chunk_id']}: 원문 조문 위치가 다름")
        head, items = split_article(source, spec["items"])
        article = dict(r, text=head.strip())
        children = child_rows(article, items)
        out.append(article)
        out.extend(children)
        report[r["chunk_id"]] = {"source_chars": len(source), "article_chars": len(article["text"]),
                                 "children": [c["chunk_id"] for c in children],
                                 "longest_child": max((len(c["text"]), c["chunk_id"]) for c in children)}
    return out, report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    rows = [json.loads(line) for line in CS.TEXT_PATH.open(encoding="utf-8")]
    out, report = build(rows)
    if args.dry_run:
        for r in out:
            if any(r["chunk_id"] == t or r["chunk_id"].startswith(t + ":") for t in TARGETS):
                print(r["chunk_id"], r["source_span"], len(r["text"]), r["text"][:70].replace("\n", " "))
        print(json.dumps(report, ensure_ascii=False))
        return
    tmp = CS.TEXT_PATH.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        for r in out:
            fh.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    tmp.replace(CS.TEXT_PATH)
    from src.data_chunking import add_law_documents as ALD
    ALD._refresh_manifest_text_part()
    from src.data_extraction import provision_index as PI
    PI.build()
    print(json.dumps({"chunks_before": len(rows), "chunks_after": len(out), **report}, ensure_ascii=False))


if __name__ == "__main__":
    main()
