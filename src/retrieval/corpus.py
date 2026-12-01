"""The shared, ordered text corpus used by lexical and dense retrieval."""
from pathlib import Path

from src.data_chunking import chunk_store as CS


def load_index_chunks(chunk_path: Path = CS.TEXT_PATH) -> list[dict]:
    chunks = [c for c in CS.iter_chunks(chunk_types=CS.RETRIEVAL_CHUNK_TYPES, source=chunk_path)
              if c.get("table_role") != "parent"]
    ids = [c["chunk_id"] for c in chunks]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate chunk_id in retrieval corpus")
    return chunks


def corpus_version(chunk_path: Path = CS.TEXT_PATH) -> str:
    from src.retrieval.bm25_retriever import file_sha256

    return file_sha256(chunk_path)[:12]
