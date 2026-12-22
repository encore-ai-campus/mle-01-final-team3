"""The shared, ordered text corpus used by lexical and dense retrieval."""
import os
import re
from pathlib import Path

from src.data_chunking import chunk_store as CS


def load_index_chunks(chunk_path: Path = CS.TEXT_PATH, *,
                      exclude_law_headings: bool | None = None) -> list[dict]:
    # 원문이 깨져 근거로 쓸 수 없는 문서는 여기서 빼지 않는다. 색인 ID 목록이 청크 파일과 같아야 하므로
    # (dense_index.from_dir/from_pgvector) 여기서 빼면 기존 색인을 다시 만들어야 한다. 대신 검색 단계인
    # bm25_retriever.candidate_indices 에서 거른다. src/retrieval/index_exclusions.py 참고.
    if exclude_law_headings is None:
        exclude_law_headings = os.getenv("EXCLUDE_LAW_HEADINGS") == "1"
    chunks = [c for c in CS.iter_chunks(chunk_types=CS.RETRIEVAL_CHUNK_TYPES, source=chunk_path)
              if c.get("table_role") not in CS.NOT_INDEXED_TABLE_ROLES and not (
                  exclude_law_headings and c.get("chunk_type") == "guide"
                  and str(c.get("source_path") or "").startswith("data/data_parsing/law/")
                  and re.match(r"^제\s*\d+\s*[장절](?!\w)", c.get("text") or ""))]
    ids = [c["chunk_id"] for c in chunks]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate chunk_id in retrieval corpus")
    return chunks


def corpus_version(chunk_path: Path = CS.TEXT_PATH) -> str:
    from src.retrieval.bm25_retriever import file_sha256

    return file_sha256(chunk_path)[:12]
