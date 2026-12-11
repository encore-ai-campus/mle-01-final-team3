"""Ownership metadata from the pinned corpus; never a record of graph traversal."""
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

NodeType = Literal["DOCUMENT", "ARTICLE", "PARAGRAPH", "ITEM", "SUBITEM", "APPENDIX", "CHUNK"]


class HierarchyNode(BaseModel):
    id: str
    nodeType: NodeType
    label: str
    documentId: str
    parentId: str | None = None
    article: int | str | None = None
    paragraph: int | str | None = None
    item: int | str | None = None
    subitem: int | str | None = None
    sourcePage: int | None = None
    sourceSpan: str | None = None
    documentVersion: str | None = None


class HierarchyEdge(BaseModel):
    type: Literal["PARENT", "BELONGS_TO_DOCUMENT"]
    fromId: str
    toId: str
    direction: Literal["OUTGOING"] = "OUTGOING"
    basis: Literal["CHUNK_METADATA"] = "CHUNK_METADATA"


class EvidenceHierarchy(BaseModel):
    documentId: str
    targetChunkId: str
    nodes: list[HierarchyNode]
    edges: list[HierarchyEdge]
    complete: bool
    issues: list[str] = Field(default_factory=list)


def build_hierarchy(chunk_id, chunks, registry, source_root):
    target = chunks[chunk_id]
    doc = target["document_id"]
    meta = registry.get(doc, {})
    version = meta.get("version") or None
    chain, issues, seen = [], [], set()
    current = chunk_id
    source_root = Path(source_root).resolve()
    while current is not None:
        if not isinstance(current, str) or not current:
            issues.append("INVALID_PARENT_ID")
            break
        if current in seen:
            issues.append(f"CYCLE:{current}")
            break
        if len(chain) >= 32:
            issues.append(f"DEPTH_LIMIT:{current}")
            break
        row = chunks.get(current)
        if row is None:
            issues.append(f"MISSING_PARENT:{current}")
            break
        if row.get("document_id") != doc:
            issues.append(f"CROSS_DOCUMENT_PARENT:{current}")
            break
        raw_path = row.get("source_path")
        try:
            path = source_root / raw_path if isinstance(raw_path, str) else None
            verified_path = (path is not None and path.resolve().is_relative_to(source_root) and path.is_file())
        except OSError:
            verified_path = False
        if (raw_path != target.get("source_path") or not verified_path
                or not isinstance(row.get("text"), str) or not row["text"].strip()):
            issues.append(f"UNVERIFIABLE_SOURCE:{current}")
            break
        seen.add(current)
        chain.append(row)
        if "parent_id" not in row:
            issues.append(f"PARENT_METADATA_UNAVAILABLE:{current}")
            break
        current = row.get("parent_id")
    nodes = [HierarchyNode(id=doc, nodeType="DOCUMENT", label=meta.get("title") or doc,
                           documentId=doc, documentVersion=version)]
    levels = {"article":"ARTICLE", "paragraph":"PARAGRAPH", "item":"ITEM", "subitem":"SUBITEM",
              "appendix":"APPENDIX", "table":"CHUNK"}
    for row in reversed(chain):
        parent = row.get("parent_id")
        if parent is not None and (not isinstance(parent,str) or not parent):
            parent = None
        positions = {}
        for key in ("article", "paragraph", "item", "subitem"):
            value = row.get(key)
            if value is not None and not ((type(value) is int and value > 0) or (isinstance(value,str) and value.strip())):
                issues.append(f"INVALID_POSITION:{row['chunk_id']}:{key}")
                value = None
            positions[key] = value
        page, span = row.get("source_page"), row.get("source_span")
        if page is not None and not (type(page) is int and page > 0):
            issues.append(f"INVALID_PAGE:{row['chunk_id']}")
            page = None
        if span is not None and not (isinstance(span,str) and span.strip()):
            issues.append(f"INVALID_SPAN:{row['chunk_id']}")
            span = None
        nodes.append(HierarchyNode(id=row["chunk_id"], nodeType=levels.get(row.get("chunk_type"), "CHUNK"),
            label=span or row["chunk_id"], documentId=doc,
            parentId=parent if row.get("parent_id") is not None else (doc if "parent_id" in row else None),
            documentVersion=version, sourcePage=page, sourceSpan=span, **positions))
    edges, visited = [], {doc}
    for node in nodes[1:]:
        if node.parentId in visited:
            edges.append(HierarchyEdge(fromId=node.id, toId=node.parentId,
                type="BELONGS_TO_DOCUMENT" if node.parentId == doc else "PARENT"))
        visited.add(node.id)
    return EvidenceHierarchy(documentId=doc, targetChunkId=chunk_id, nodes=nodes, edges=edges,
                             complete=not issues, issues=issues)
