"""Legal locations come from labels, never from the ambiguous legacy :V suffix.

Legacy IDs stay stable. New article branches use :SNNN; :VNNN is reserved
for repeated chunks. The same normalization is used by migration and indexing.
"""
import re

ARTICLE = re.compile(r"^\s*제\s*(\d+)\s*조(?:\s*의\s*(\d+))?")
HEADING = re.compile(r"^\s*제\s*\d+\s*[편장절관](?:\s|$)")
LEGAL_TYPES = {"article", "paragraph", "item", "subitem"}
ARTICLE_ID = re.compile(r":A\d+$")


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
        yield row
