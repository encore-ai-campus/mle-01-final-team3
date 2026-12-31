"""조항(청크) 단위 시행 기간: data/chunk_validity_overrides.csv.

날짜는 청크 본문과 따로 관리한다(청킹 규칙 합의서 13절). 검색 말뭉치(corpus.load_index_chunks)는 청크 파일을 읽은 뒤
이 파일의 날짜를 메모리에서 덧씌운다(overlay). 그래서 날짜만 바뀌면 청크 파일·본문 지문(corpus_body_sha256)·
임베딩이 그대로이고, body-v1 색인은 다시 만들지 않는다. 아래 apply 는 청크 파일에도 날짜를 써 넣던 예전 방식이며,
청크 파일을 직접 읽는 도구를 위해 남겨 둔다(필수 아님).

문서 전체에 시행일 하나만 붙이면 부칙의 '다만, ○○는 고시한 날부터 시행한다' 같은 조항별 시행일을 표현할 수 없다.
검색 필터(bm25_retriever.candidate_indices)와 결과의 temporalStatus(make_hit)는 이미 청크에
effective_from·effective_to·validity_verified 가 있으면 문서 값보다 우선해 쓴다. 이 모듈은 사람이 law.go.kr 원문과 대조해
승인한 조항별 기간을 그 필드로 청크에 넣는다.

- 다시 청킹하면(add_law_documents, split_law_annexes 등) 필드가 사라지므로 그 뒤에 apply 를 다시 실행한다(멱등).
- 이 파일로 넣은 청크에는 validity_basis 를 남긴다. 파일에서 지운 행은 다음 apply 때 청크에서도 지운다.
- 청크 ID가 코퍼스에 없으면 아무것도 바꾸지 않고 멈춘다.

사용:
  python -m src.retrieval.chunk_validity apply        # 적용
  python -m src.retrieval.chunk_validity check        # 코퍼스와 파일이 맞는지만 확인
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from src.data_chunking import chunk_store as CS
from src.retrieval.bm25_retriever import ROOT
from src.retrieval.document_status import _fmt, temporal_status

OVERRIDES_PATH = ROOT / "data" / "chunk_validity_overrides.csv"
FIELDS = ["chunk_id", "effective_from", "effective_to", "validity_verified", "basis", "note", "evidence_url"]
CHUNK_KEYS = ("effective_from", "effective_to", "validity_verified", "validity_basis")


def load(path: Path = OVERRIDES_PATH) -> dict[str, dict]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = set(FIELDS) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"chunk validity overrides missing columns: {sorted(missing)}")
        out = {}
        for row in reader:
            cid = row["chunk_id"]
            if cid in out:
                raise ValueError(f"duplicate chunk_id: {cid}")
            if row["validity_verified"] not in ("True", "False"):
                raise ValueError(f"validity_verified must be True or False: {cid}")
            if not row["basis"]:
                raise ValueError(f"basis is required: {cid}")
            for key in ("effective_from", "effective_to"):
                if row[key] and _fmt(row[key]) != row[key]:
                    raise ValueError(f"{key} must be YYYY-MM-DD: {cid}")
            temporal_status(row, "2000-01-01")  # 시작일 < 종료일 확인
            out[cid] = row
        return out


# 운영 청크 파일의 날짜 파일. 다른 청크 파일(후보·테스트)은 같은 폴더의 chunk_validity_overrides.csv 를 쓴다.
DEFAULT_TEXT_PATH = ROOT / "data" / "data_chunking" / "text_chunks.jsonl"
SIBLING_NAME = "chunk_validity_overrides.csv"


def dates_path_for(chunk_path: Path) -> Path | None:
    """청크 파일에 짝지은 날짜 파일. 없으면 None(청크 파일에 적힌 날짜를 그대로 쓴다)."""
    chunk_path = Path(chunk_path)
    if chunk_path.resolve() == DEFAULT_TEXT_PATH.resolve():
        return OVERRIDES_PATH if OVERRIDES_PATH.exists() else None
    sibling = chunk_path.parent / SIBLING_NAME
    return sibling if sibling.exists() else None


def merge_dates(chunk: dict, overrides: dict[str, dict]) -> dict:
    """apply 와 같은 규칙으로 날짜를 덧씌운 새 dict. 파일에서 빠진 행은 이 모듈이 넣은 필드만 지운다."""
    cid = chunk["chunk_id"]
    if cid in overrides:
        return {**chunk, **chunk_fields(overrides[cid])}
    if "validity_basis" in chunk:
        return {k: v for k, v in chunk.items() if k not in CHUNK_KEYS}
    return chunk


def overlay(chunks: list[dict], overrides: dict[str, dict], known_ids: set[str] | None = None) -> list[dict]:
    """검색 말뭉치에 날짜를 덧씌운다. 날짜 파일의 ID가 청크 파일에 없으면 멈춘다(오타로 날짜가 빠지는 일 방지)."""
    known = known_ids if known_ids is not None else {c["chunk_id"] for c in chunks}
    unknown = sorted(set(overrides) - known)
    if unknown:
        raise ValueError(f"날짜 파일에 있는데 청크 파일에 없는 청크 ID: {unknown[:10]}")
    return [merge_dates(c, overrides) for c in chunks]


def dates_sha256(path: Path | None) -> str | None:
    """날짜 파일 지문(기록용). 색인 정체성에는 넣지 않는다."""
    if path is None:
        return None
    import hashlib
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def chunk_fields(row: dict) -> dict:
    return {"effective_from": row["effective_from"] or None, "effective_to": row["effective_to"] or None,
            "validity_verified": row["validity_verified"] == "True", "validity_basis": row["basis"]}


def apply(text_path: Path = CS.TEXT_PATH, path: Path = OVERRIDES_PATH, *, write: bool = True) -> dict:
    overrides = load(path)
    lines = text_path.read_text(encoding="utf-8").splitlines(keepends=True)
    seen, changed, cleared, out = set(), 0, 0, []
    for line in lines:
        chunk = json.loads(line)
        cid = chunk["chunk_id"]
        before = {k: chunk.get(k) for k in CHUNK_KEYS if k in chunk}
        if cid in overrides:
            seen.add(cid)
        elif "validity_basis" in chunk:   # 파일에서 빠진 행: 이 모듈이 넣은 필드만 지운다
            cleared += 1
        chunk = merge_dates(chunk, overrides)
        after = {k: chunk.get(k) for k in CHUNK_KEYS if k in chunk}
        if after != before:
            changed += 1
            out.append(json.dumps(chunk, ensure_ascii=False, separators=(",", ":")) + "\n")
        else:
            out.append(line)
    unknown = sorted(set(overrides) - seen)
    if unknown:
        raise ValueError(f"코퍼스에 없는 청크 ID(아무것도 바꾸지 않음): {unknown}")
    if write and changed:
        tmp = text_path.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(out), encoding="utf-8", newline="\n")
        tmp.replace(text_path)
        if text_path == CS.TEXT_PATH:
            from src.data_chunking import add_law_documents as ALD
            ALD._refresh_manifest_text_part()
    return {"rows": len(overrides), "changed_chunks": changed, "cleared_chunks": cleared}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["apply", "check"])
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    result = apply(write=args.cmd == "apply")
    print(json.dumps(result, ensure_ascii=False))
    return 1 if args.cmd == "check" and result["changed_chunks"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
