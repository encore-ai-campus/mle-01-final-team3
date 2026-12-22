"""Mark page-boundary chunk pairs whose sentence continues on the next page.

청킹 규칙 합의서 3절: 한 청크가 페이지를 넘지 않게 나누므로, 페이지 끝에서 끊긴 문장은 다음 쪽 첫 청크에서
끝난다. 원문 위치는 그대로 두고, 이어지는 두 청크를 서로 가리키는 정보만 남긴다.
  - 앞 청크: continues_to = 다음 쪽 첫 청크 ID
  - 뒤 청크: continued_from = 앞 쪽 마지막 청크 ID
검색 단계는 SEARCH_ATTACH_CONTINUATION=1 일 때만 이 정보로 이웃 청크를 함께 보여 준다
(src/retrieval/continued_chunks.py). 기본은 꺼져 있다.

판단 기준(고정):
  1. 후보: 같은 문서의 쪽 기반(:PG) PDF 청크 중 p쪽의 마지막 청크와 p+1쪽의 첫 청크. 표·그림 청크는 뺀다.
  2. 쪽마다 반복되는 머리말·꼬리말(같은 문서에서 3쪽 이상 같은 줄, 숫자는 무시)은 비교에서 뺀다.
  3. 본문 확인: 앞 청크 마지막 줄이 25자 이상이고 문장 끝(마침표·"다"·"함"·"것"·닫는 괄호 등)이 아니며
     한글·쉼표·여는 괄호로 끝난다. 뒤 청크 첫 줄은 번호·기호·조문·"표 N" 같은 새 단위로 시작하지 않고,
     15자 미만 제목 줄이 아니며, 둘 다 숫자로 시작하는 표 행이 아니다.
Stage order: ... -> add_heading_paths_20261222 -> this. text_chunks_dated.jsonl 을 그 자리에서 고친다.
다시 실행해도 결과가 같다.
"""

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHUNKS = ROOT / "tmp/chunking_candidate_20261222/text_chunks_dated.jsonl"

SPAN = re.compile(r"^page (\d+), lines (\d+)-(\d+)")
SENTENCE_END = re.compile(r"([.。!?:;…]|[다함음됨임요것]|[)\]」』>》])\s*$")
NEW_UNIT = re.compile(
    r"^(\d+[.)]|\d+-\d+|[가-하][.)]|\(\d+\)|\([가-하]\)|[①-⑳]|[○●◦▪■□◆◇※\-–•·*▶▷>]"
    r"|제\s*\d+\s*[조장절관]|<|\[|【|Q\b|A\b|부\s*칙|사례|질의|답변|표\s*\d|그림\s*\d|\d+\s*$)")
TAIL = re.compile(r"[가-힣,(]\s*$")
HEAD = re.compile(r"^[가-힣a-z(「“‘\"'0-9]")
SKIP_ROLES = {"parent", "figure", "row"}
CONTINUATION_KEYS = ("continues_to", "continued_from")


def lines(text):
    return [line.strip() for line in text.split("\n") if line.strip()]


def norm(line):
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", line)).strip()


def continues(last, first):
    if len(last) < 25 or SENTENCE_END.search(last) or not TAIL.search(last):
        return False
    if NEW_UNIT.match(first) or not HEAD.match(first):
        return False
    if re.match(r"^\d", last) and re.match(r"^\d", first):
        return False
    return not (len(first) < 15 and not re.search(r"[.다]$", first))


def pairs(rows):
    by_doc = defaultdict(lambda: defaultdict(list))
    for row in rows:
        span = SPAN.match(row.get("source_span") or "")
        if (":PG" in row["chunk_id"] and row["source_path"].endswith(".json") and span
                and row.get("table_role") not in SKIP_ROLES and row["chunk_type"] in ("guide", "case")):
            by_doc[row["document_id"]][int(span.group(1))].append(row)
    found = []
    for pages in by_doc.values():
        heads, foots = Counter(), Counter()
        for chunks in pages.values():
            heads.update({norm(x) for x in lines(chunks[0]["text"])[:2]})
            foots.update({norm(x) for x in lines(chunks[-1]["text"])[-2:]})
        running_heads = {k for k, v in heads.items() if v >= 3}
        running_foots = {k for k, v in foots.items() if v >= 3}
        for page in sorted(pages):
            if page + 1 not in pages:
                continue
            before, after = pages[page][-1], pages[page + 1][0]
            tail = [x for x in lines(before["text"]) if norm(x) not in running_foots]
            head = [x for x in lines(after["text"]) if norm(x) not in running_heads]
            if tail and head and continues(tail[-1], head[0]):
                found.append((before, after))
    return found


def main():
    rows = [json.loads(line) for line in CHUNKS.read_text(encoding="utf-8").splitlines()]
    for row in rows:
        for key in CONTINUATION_KEYS:
            row.pop(key, None)
    found = pairs(rows)
    for before, after in found:
        before["continues_to"] = after["chunk_id"]
        after["continued_from"] = before["chunk_id"]
    tmp = CHUNKS.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows),
                   encoding="utf-8", newline="\n")
    tmp.replace(CHUNKS)
    print(json.dumps({"continued_pairs": len(found),
                      "documents": len({b["document_id"] for b, _ in found})}, ensure_ascii=False))


if __name__ == "__main__":
    main()
