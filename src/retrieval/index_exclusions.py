"""검색에서 뺄 문서: data/index_excluded_documents.csv → bm25_retriever.candidate_indices.

문서를 통째로 빼는 것은 과거 판도 검색 대상에 두는 기존 동작의 예외다. 원문 추출이 깨져 근거로 내보낼 수
없는 문서에만 쓴다. 판이 오래됐다는 이유만으로는 빼지 않는다(판은 전부 유지하고 같은 판 중복만 제거하는
것이 청크 판 정책이다).

거르는 자리는 색인 구성(corpus.load_index_chunks)이 아니라 검색 단계다. dense_index 는 색인의 ID 목록이
청크 파일과 같은지 확인하므로(from_dir·from_pgvector), 색인 구성에서 빼면 이미 만든 dense 색인과 pgvector
적재본을 전부 다시 만들어야 한다. 검색 단계에서 거르면 색인은 그대로 두고 바로 적용된다. bm25·dense·
v17 법령 확장 경로가 모두 candidate_indices 를 거치므로 한 군데만 고치면 된다.

- 뺄 문서마다 대체 판(replacement_document_id)을 적는다. 대체 판이 없으면 그 주제의 근거가 사라지므로
  비워 두지 않는다.
- document_registry.csv 에 없는 문서 ID, 자기 자신을 대체 판으로 적은 행은 오류로 멈춘다.
- 코퍼스에 청크가 하나도 없는 문서 ID는 오류로 멈춘다. 오타나 이미 사라진 문서를 알아채기 위해서다.
- 환경 변수 INDEX_EXCLUDE_DOCUMENTS=0 으로 끄면 뺀 문서가 다시 색인에 들어간다. 빼기 전후를 같은
  평가셋으로 비교할 때 쓴다.

사용:
  python -m src.retrieval.index_exclusions check   # 파일과 코퍼스가 맞는지 확인하고 영향 청크 수 출력
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from functools import lru_cache
from pathlib import Path

from src.data_chunking import chunk_store as CS

ROOT = Path(__file__).resolve().parents[2]
EXCLUSIONS_PATH = ROOT / "data" / "index_excluded_documents.csv"
REGISTRY_PATH = ROOT / "data" / "document_registry.csv"
FIELDS = ["document_id", "title", "reason", "replacement_document_id", "decided_on", "basis"]


def _registry(path: Path = REGISTRY_PATH) -> dict[str, str]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {r["document_id"]: r.get("title", "") for r in csv.DictReader(fh)}


def load(path: Path = EXCLUSIONS_PATH, *, registry: dict[str, str] | None = None) -> dict[str, dict]:
    if not path.exists():
        return {}
    known = _registry() if registry is None else registry
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = set(FIELDS) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"index exclusions missing columns: {sorted(missing)}")
        out: dict[str, dict] = {}
        for row in reader:
            doc = (row["document_id"] or "").strip()
            if not doc:
                raise ValueError("document_id is required")
            if doc in out:
                raise ValueError(f"duplicate document_id: {doc}")
            if known and doc not in known:
                raise ValueError(f"document_id not in document_registry.csv: {doc}")
            if not row["reason"]:
                raise ValueError(f"reason is required: {doc}")
            if not row["basis"]:
                raise ValueError(f"basis is required: {doc}")
            replacement = (row["replacement_document_id"] or "").strip()
            if not replacement:
                raise ValueError(f"replacement_document_id is required: {doc}")
            if replacement == doc:
                raise ValueError(f"replacement_document_id must differ from document_id: {doc}")
            if known and replacement not in known:
                raise ValueError(f"replacement_document_id not in document_registry.csv: {replacement}")
            out[doc] = row
        return out


@lru_cache(maxsize=4)
def _ids(path: Path, mtime: float) -> frozenset[str]:
    return frozenset(load(path))


def excluded_ids(path: Path = EXCLUSIONS_PATH, *, enabled: bool | None = None) -> frozenset[str]:
    """검색에서 뺄 document_id. 꺼져 있거나 파일이 없으면 빈 집합.

    candidate_indices 가 청크 하나씩 부르기도 하므로 파일을 매번 읽지 않는다. 파일을 고치면
    수정 시각이 바뀌어 다시 읽는다.
    """
    if enabled is None:
        enabled = os.getenv("INDEX_EXCLUDE_DOCUMENTS", "1") != "0"
    if not enabled or not path.exists():
        return frozenset()
    return _ids(path, path.stat().st_mtime)


def check(path: Path = EXCLUSIONS_PATH, chunk_path: Path = CS.TEXT_PATH) -> int:
    rows = load(path)
    if not rows:
        print("뺄 문서 없음")
        return 0
    counts: dict[str, int] = {doc: 0 for doc in rows}
    replacement_counts: dict[str, int] = {r["replacement_document_id"]: 0 for r in rows.values()}
    for chunk in CS.iter_chunks(chunk_types=CS.RETRIEVAL_CHUNK_TYPES, source=chunk_path):
        doc = chunk.get("document_id")
        if doc in counts:
            counts[doc] += 1
        if doc in replacement_counts:
            replacement_counts[doc] += 1
    problems = [doc for doc, n in counts.items() if n == 0]
    for doc, row in rows.items():
        rep = row["replacement_document_id"]
        print(f"{doc}  {counts[doc]:>4}개 제외  ← 대체 {rep} ({replacement_counts[rep]}개)  {row['reason']}")
        if replacement_counts[rep] == 0:
            problems.append(f"{doc}: 대체 판 {rep} 의 청크가 코퍼스에 없음")
    print(f"합계 {sum(counts.values())}개 청크를 색인에서 뺀다")
    if problems:
        print("문제:", *problems, sep="\n  ")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check"])
    args = parser.parse_args(argv)
    return check() if args.command == "check" else 0


if __name__ == "__main__":
    sys.exit(main())
