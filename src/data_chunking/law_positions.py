"""Legal locations come from labels, never from the ambiguous legacy :V suffix.

Legacy IDs stay stable. New article branches use :SNNN; :VNNN is reserved
for repeated chunks. The same normalization is used by migration and indexing.

조의N 보정 (2026-12-16): 법령 JSON 청커(structured_chunks._law_chunks)는 항·호·목 위치를
"제20조 제1항 제2호"처럼 '의N' 없이 적고, ID에도 조의N을 담지 못해 겹친 청크에 :V 꼬리를 붙였다.
그래서 제20조의3의 호가 "제20조 제1항 제2호"로 보이고 부모도 제20조 제1항을 가리켰다.
ID는 그대로 두고, article_sub가 정해진 청크의 source_span 앞에 '의N'을 넣고
부모가 다른 조(조의N)를 가리키면 같은 조·항·호의 청크로 옮긴다.
"""
import re

ARTICLE = re.compile(r"^\s*제\s*(\d+)\s*조(?:\s*의\s*(\d+))?")
HEADING = re.compile(r"^\s*제\s*\d+\s*[편장절관](?:\s|$)")
LEGAL_TYPES = {"article", "paragraph", "item", "subitem"}
ARTICLE_ID = re.compile(r":A\d+$")
_SPAN_ARTICLE = re.compile(r"^(\s*제\s*(\d+)\s*조)(?!\s*의\s*\d)")


def _span_with_branch(span, article, branch):
    """'제20조 제1항 제2호' + (20, 3) → '제20조의3 제1항 제2호'. 이미 '의N'이 있거나 조 번호가 다르면 그대로."""
    m = _SPAN_ARTICLE.match(span or "")
    if not branch or not m or int(m.group(2)) != article:
        return span
    return f"{m.group(1)}의{branch}{span[m.end():]}"


def _parent_key(row):
    """이 청크의 부모가 가져야 할 위치 (문서, 조, 조의N, 항, 호). 조문 청크는 부모가 없다."""
    kind = row.get("chunk_type")
    base = (row["document_id"], row.get("article"), row.get("article_sub"))
    if kind == "paragraph":
        return (*base, None, None)
    if kind == "item":
        return (*base, row.get("paragraph"), None)
    if kind == "subitem":
        return (*base, row.get("paragraph"), row.get("item"))
    return None


def _own_key(row):
    kind = row.get("chunk_type")
    base = (row["document_id"], row.get("article"), row.get("article_sub"))
    return {"article": (*base, None, None), "paragraph": (*base, row.get("paragraph"), None),
            "item": (*base, row.get("paragraph"), row.get("item"))}.get(kind)


def _is_heading(row) -> bool:
    """조문 자리(…:ANNN)를 차지한 편·장·절·관 제목. 이미 guide 로 바뀐 행도 포함(재실행 멱등)."""
    return (row.get("chunk_type") in ("article", "guide") and bool(ARTICLE_ID.search(row.get("chunk_id") or ""))
            and bool(HEADING.match(row.get("text") or "")))


def normalize_positions(rows):
    """조문 위치 보정. 장 제목 청크는 guide 로 바꾸고, 그 아래에 매달린 항·호 청크의 parent_id 를
    같은 조 번호의 실제 조문 청크(장 제목 ID + ':V…', 입력에서 항·호보다 먼저 나온다)로 옮긴다."""
    active = {}
    pending_heads: set[str] = set()      # 실제 조문을 아직 못 찾은 장 제목 ID
    parent_remap: dict[str, str] = {}    # 장 제목 ID → 실제 조문 ID
    position: dict[str, tuple] = {}      # 지나온 조·항·호 청크 ID → 위치
    latest: dict[tuple, str] = {}        # 위치 → 가장 최근 청크 ID (문서 순서라 가장 가까운 판)
    for original in rows:
        row = dict(original)
        if row.get("parent_id") in parent_remap:
            row["parent_id"] = parent_remap[row["parent_id"]]
        if _is_heading(row):
            pending_heads.add(row["chunk_id"])
        elif row.get("chunk_type") == "article":
            prefix = (row.get("chunk_id") or "").rsplit(":", 1)[0]
            if prefix in pending_heads:
                parent_remap[prefix] = row["chunk_id"]
                pending_heads.discard(prefix)
        if row.get("chunk_type") not in LEGAL_TYPES:
            yield row
            continue
        doc = row["document_id"]
        if row.get("article") is None:
            yield row
            continue
        if row["chunk_type"] == "article":
            text = row.get("text") or ""
            if HEADING.match(text):
                row.update(chunk_type="guide", article=None, article_sub=None,
                           paragraph=None, item=None, subitem=None)
                active.pop(doc, None)
                yield row
                continue
            label = ARTICLE.match(text)
        else:
            label = None
        label = label or ARTICLE.match(row.get("source_span") or "")
        branch = row.get("article_sub")
        if label and label.group(2):
            branch = int(label.group(2))
        elif row["chunk_type"] == "article":
            branch = None if label else branch
        elif branch is None and active.get(doc, (None,))[0] == row.get("article"):
            branch = active[doc][1]
        row["article_sub"] = branch
        if row["chunk_type"] == "article":
            active[doc] = (row.get("article"), branch)
        row["source_span"] = _span_with_branch(row.get("source_span"), row["article"], branch)
        want = _parent_key(row)
        have = position.get(row.get("parent_id"))
        if want and have and have[:3] != want[:3]:
            # 항 청크가 없는 조(원문에 ①이 없어 빈 항으로 감싼 호)는 조문 청크로
            fallback = latest.get((*want[:3], None, None))
            if latest.get(want):
                row["parent_id"] = latest[want]
            elif fallback:
                row["parent_id"] = fallback
                if row.get("paragraph") is not None:   # 원문에 없는 항이므로 위치에서도 뺀다
                    row["source_span"] = re.sub(rf"\s*제\s*{row['paragraph']}\s*항", "", row["source_span"] or "", count=1)
        if (own := _own_key(row)) is not None:
            position[row["chunk_id"]] = own
            latest[own] = row["chunk_id"]
        yield row
