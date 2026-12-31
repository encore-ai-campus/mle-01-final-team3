"""The shared, ordered text corpus used by lexical and dense retrieval.

본문과 날짜는 따로 관리한다(청킹 규칙 합의서 13절).
- 본문: 청크 파일. corpus_body_sha256 은 날짜 항목(DATE_KEYS)을 뺀 지문이라 날짜만 바뀌면 그대로다.
- 날짜: chunk_validity.dates_path_for(청크 파일)의 날짜 파일. load_index_chunks 가 읽을 때마다 덧씌운다.
"""
import hashlib
import json
import os
import re
from pathlib import Path

from src.data_chunking import chunk_store as CS

# 시행 기간을 나타내는 청크 항목. 본문 지문에서 뺀다.
DATE_KEYS = frozenset({"effective_from", "effective_to", "validity_verified", "validity_basis", "temporal_conflict"})
_AUTO = object()


def load_index_chunks(chunk_path: Path = CS.TEXT_PATH, *,
                      exclude_law_headings: bool | None = None, dates_path=_AUTO) -> list[dict]:
    # 원문이 깨져 근거로 쓸 수 없는 문서는 여기서 빼지 않는다. 색인 ID 목록이 청크 파일과 같아야 하므로
    # (dense_index.from_dir/from_pgvector) 여기서 빼면 기존 색인을 다시 만들어야 한다. 대신 검색 단계인
    # bm25_retriever.candidate_indices 에서 거른다. src/retrieval/index_exclusions.py 참고.
    # dates_path: 생략하면 청크 파일에 짝지은 날짜 파일을 쓰고, None 이면 청크 파일에 적힌 날짜만 쓴다.
    from src.retrieval import chunk_validity

    if exclude_law_headings is None:
        exclude_law_headings = os.getenv("EXCLUDE_LAW_HEADINGS") == "1"
    if dates_path is _AUTO:
        dates_path = chunk_validity.dates_path_for(chunk_path)
    known_ids, chunks = set(), []
    for c in CS.iter_chunks(source=chunk_path):
        known_ids.add(c["chunk_id"])
        if (c.get("chunk_type") in CS.RETRIEVAL_CHUNK_TYPES
                and c.get("table_role") not in CS.NOT_INDEXED_TABLE_ROLES and not (
                    exclude_law_headings and c.get("chunk_type") == "guide"
                    and str(c.get("source_path") or "").startswith("data/data_parsing/law/")
                    and re.match(r"^제\s*\d+\s*[장절](?!\w)", c.get("text") or ""))):
            chunks.append(c)
    ids = [c["chunk_id"] for c in chunks]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate chunk_id in retrieval corpus")
    if dates_path is not None:
        chunks = chunk_validity.overlay(chunks, chunk_validity.load(Path(dates_path)), known_ids)
    return chunks


def corpus_body_sha256(chunk_path: Path = CS.TEXT_PATH) -> str:
    """청크 파일에서 날짜 항목을 뺀 본문 지문. 줄바꿈·항목 순서·날짜가 달라도 본문이 같으면 같다."""
    digest = hashlib.sha256()
    with Path(chunk_path).open(encoding="utf-8") as fh:
        for no, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                chunk = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"청크 파일을 읽을 수 없다: {chunk_path}:{no}") from exc
            body = {k: v for k, v in chunk.items() if k not in DATE_KEYS}
            digest.update(json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))
            digest.update(b"\n")
    return digest.hexdigest()


def corpus_version(chunk_path: Path = CS.TEXT_PATH) -> str:
    from src.retrieval.bm25_retriever import file_sha256

    return file_sha256(chunk_path)[:12]
