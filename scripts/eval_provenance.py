"""검색 평가 결과를 나중에 같은 조건으로 재현할 수 있게 실행 조건과 평가 지표를 남긴다.

- run_provenance(): git 커밋·미커밋 변경, 청크·라벨 파일 해시, 색인 문맥·질의 확장 버전
- rank_metrics(): 정답 순위 목록에서 Hit@1·Hit@5·MRR@5 (미검색은 0)
- group_duplicates(), overlapping_ids(): 광고 문구가 같은 표본 찾기 (공백·문장부호·따옴표 차이는 같은 문구로 본다)
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
import re
import subprocess
from pathlib import Path

from src.data_chunking import chunk_store as CS
from src.retrieval.bm25_retriever import ROOT, TOKENIZER_VERSION, file_sha256
from src.retrieval.legal_query_expansion import STRATEGY_VERSION


def _git(*args: str) -> str | None:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def run_provenance(*, index_version: str | None, files: Mapping[str, Path], chunk_path: Path = CS.TEXT_PATH) -> dict:
    """전체 색인 ID를 줄이지 않고 그대로 남긴다. src/·scripts/에 미커밋 변경이 있으면 dirty=True.

    색인 문맥 버전은 BM25 tokenizer_version과 Dense가 들어 있는 index_version 문자열에 모두 기록된다.
    """
    dirty = _git("status", "--porcelain", "--", "src", "scripts")
    return {
        "git_commit": _git("rev-parse", "HEAD"),
        "git_dirty": None if dirty is None else bool(dirty),
        "index_version": index_version,
        "tokenizer_version": TOKENIZER_VERSION,
        "expansion_strategy": STRATEGY_VERSION,
        "chunk_sha256": file_sha256(chunk_path),
        "file_sha256": {name: file_sha256(path) for name, path in files.items()},
    }


def rank_metrics(ranks: Iterable[int | None], k: int = 5) -> dict:
    """ranks는 표본별 첫 정답 순위(1부터, 없으면 None). k 밖 순위는 미검색으로 센다."""
    ranks = list(ranks)
    n = len(ranks)
    within = [r for r in ranks if r is not None and r <= k]
    return {"n": n, "hit@1": sum(r == 1 for r in within), f"hit@{k}": len(within),
            f"mrr@{k}": round(sum(1 / r for r in within) / n, 4) if n else None}


def normalize_copy(text: str) -> str:
    return re.sub(r"[\W_]+", "", text or "")


def group_duplicates(cases: Iterable[Mapping], id_key: str, text_key: str) -> dict[str, list[str]]:
    """대표 표본 ID → 같은 문구의 표본 ID들(대표 포함, 입력 순서). 대표는 처음 나온 표본."""
    groups: dict[str, list[str]] = {}
    for case in cases:
        groups.setdefault(normalize_copy(case[text_key]), []).append(case[id_key])
    return {ids[0]: ids for ids in groups.values()}


def overlapping_ids(text: str, others: Iterable[Mapping], id_key: str, text_key: str) -> list[str]:
    """text와 같은 문구인 다른 평가셋 표본 ID들."""
    key = normalize_copy(text)
    return [other[id_key] for other in others if normalize_copy(other[text_key]) == key]
