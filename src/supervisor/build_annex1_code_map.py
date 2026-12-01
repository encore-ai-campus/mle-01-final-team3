"""시행령 별표 1 행 청크 → 위반 유형 코드 표를 만든다.

별표 1은 행마다 청크가 나뉘어 있고, 목 행("라. …")에는 몇 호인지가 없다. 청크 파일 순서대로 읽으며
바로 앞의 호 행("1. …")을 기억해 코드를 붙인다. 호·목 머리가 없는 이어지는 행은 바로 앞 행의 코드를 잇는다.

- 목 코드(N-가 …)가 목록에 있으면 그 코드, 없고 호 코드(N)만 있으면 호 코드 (예: 제8호의 가·나목 → 8)
- 호 본문이 "다만, 다음 각 목 … 제외"인 경우 그 목들은 예외라서 [] (예: 제3호 가~라목)
- "비고" 행부터 끝까지는 부당 광고로 보지 않는 예외라서 []

고시 「식품등의 부당한 표시 또는 광고의 내용 기준」 별표 1(한약의 처방명 및 유사 명칭)은 시행령 별표 1 제2호 가목
("의약품에만 사용되는 명칭(한약의 처방명을 포함한다)")을 구체화한 목록이라 모든 행에 2-가를 붙인다.
고시 별표 1의 제목이 "한약의 처방명"이 아니면(개정으로 번호가 바뀐 경우 등) 붙이지 않는다.

    python -m src.supervisor.build_annex1_code_map [--chunks data/data_chunking/text_chunks.jsonl]

결과 data/agent_contract/annex1_violation_codes.json의 rows는 사람이 눈으로 검수할 수 있게 본문 앞부분을 함께 남긴다.
청크 파일이 바뀌면(청크 ID 변경) 다시 만든다.
"""

import argparse
import csv
import hashlib
import json
import re
from pathlib import Path

from .violation_codes import ANNEX1_CODE_MAP, VIOLATION_CODES, item_codes, normalize_title

ROOT = Path(__file__).resolve().parents[2]
DECREE = "식품등의표시광고에관한법률시행령"
NOTICE = "식품등의부당한표시또는광고의내용기준"
HERBAL_NAMES = "한약의 처방명"
_ANNEX1 = re.compile(r"^별표\s*1(?!\d)")
_ITEM = re.compile(r"^\s*(\d+)\.\s")
_SUBITEM = re.compile(r"^\s*([가-하])\.\s")


def document_ids(registry: Path, title: str) -> set[str]:
    with registry.open(encoding="utf-8-sig", newline="") as f:
        return {row["document_id"] for row in csv.DictReader(f) if normalize_title(row["title"]) == title}


def _row(chunk: dict, codes: list[str]) -> dict:
    return {"chunkId": chunk["chunk_id"], "codes": list(codes), "text": re.sub(r"\s+", " ", (chunk.get("text") or "").strip())[:80]}


def notice_annex1_rows(chunks: list[dict]) -> list[dict]:
    """고시 별표 1(한약의 처방명 및 유사 명칭) → 모든 행 2-가."""
    codes = ["2-가"] if any(HERBAL_NAMES in (chunk.get("text") or "") for chunk in chunks) else []
    return [_row(chunk, codes) for chunk in chunks]


def annex1_rows(chunks: list[dict]) -> list[dict]:
    """별표 1 청크(파일 순서)마다 코드를 붙인다."""
    rows, item, exceptions, in_note, codes = [], None, False, False, []
    for chunk in chunks:
        text = (chunk.get("text") or "").strip()
        if text.startswith("비고"):
            in_note = True
        if in_note:
            codes = []
        elif (head := _ITEM.match(text)) and 1 <= int(head.group(1)) <= 8:
            item = int(head.group(1))
            exceptions = "다만" in text
            codes = item_codes(item)
        elif (head := _SUBITEM.match(text)) and item is not None:
            code = f"{item}-{head.group(1)}"
            if code in VIOLATION_CODES:
                codes = [code]
            else:
                codes = [] if exceptions or str(item) not in VIOLATION_CODES else [str(item)]
        elif chunk.get("table_role") == "parent" or item is None:
            codes = []  # 표 전체 청크나 첫 호 이전 머리말
        rows.append(_row(chunk, codes))
    return rows


def build(chunk_path: Path, registry: Path) -> dict:
    decree, notice = document_ids(registry, DECREE), document_ids(registry, NOTICE)
    if not decree:
        raise SystemExit(f"레지스트리에 시행령 문서가 없습니다: {registry}")
    decree_chunks, notice_chunks = [], []
    with chunk_path.open(encoding="utf-8") as f:
        for line in f:
            chunk = json.loads(line)
            if not _ANNEX1.match(chunk.get("source_span") or ""):
                continue
            if chunk.get("document_id") in decree:
                decree_chunks.append(chunk)
            elif chunk.get("document_id") in notice:
                notice_chunks.append(chunk)
    if not decree_chunks:
        raise SystemExit("시행령 별표 1 청크를 찾지 못했습니다.")
    return {
        "schemaVersion": "1.0",
        "source": {
            "chunkPath": chunk_path.relative_to(ROOT).as_posix() if chunk_path.is_relative_to(ROOT) else str(chunk_path),
            "sha256": hashlib.sha256(chunk_path.read_bytes()).hexdigest(),
            "documentIds": sorted({chunk["document_id"] for chunk in decree_chunks + notice_chunks}),
        },
        "rows": annex1_rows(decree_chunks) + notice_annex1_rows(notice_chunks),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--chunks", type=Path, default=ROOT / "data" / "data_chunking" / "text_chunks.jsonl")
    parser.add_argument("--registry", type=Path, default=ROOT / "data" / "document_registry.csv")
    parser.add_argument("--out", type=Path, default=ANNEX1_CODE_MAP)
    args = parser.parse_args()
    result = build(args.chunks.resolve(), args.registry)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    coded = sum(bool(row["codes"]) for row in result["rows"])
    print(f"별표 1 청크 {len(result['rows'])}개 중 코드가 붙은 청크 {coded}개 → {args.out}")


if __name__ == "__main__":
    main()
