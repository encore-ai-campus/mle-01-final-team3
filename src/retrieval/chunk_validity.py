"""조항(청크) 단위 시행 기간: data/chunk_validity_overrides.csv → text_chunks.jsonl.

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
            chunk.update(chunk_fields(overrides[cid]))
        elif "validity_basis" in chunk:   # 파일에서 빠진 행: 이 모듈이 넣은 필드만 지운다
            for key in CHUNK_KEYS:
                chunk.pop(key, None)
            cleared += 1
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
