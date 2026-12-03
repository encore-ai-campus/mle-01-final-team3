"""기존 LLM 추출 레코드 중 색인에 유일하게 맞는 법조항만 재처리한다.

LLM 호출 없이 기존 원문 근거·개체·관계를 보존하고, 확정 가능한 공식 키만 채운다.
  python -m scripts.retry_exact_legal --input output/extraction_core/llm.jsonl \
    --rejects output/extraction_core/rejects_20261203.jsonl \
    --out output/extraction_core/retry_20261203.jsonl
"""

import argparse
import json
from pathlib import Path

from src.data_extraction.llm_ner_re import resolve_exact_legal_entities


def reprocess(inputs: list[Path], candidates: Path, output: Path) -> dict:
    ids = {json.loads(line)["record_id"] for line in candidates.open(encoding="utf-8") if line.strip()}
    found = set()
    written = provisions = documents = 0
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as out:
        for path in inputs:
            with path.open(encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    record = json.loads(line)
                    record_id = record.get("extraction_id")
                    if record_id not in ids:
                        continue
                    if record_id in found:
                        raise ValueError(f"중복 추출 레코드: {record_id}")
                    found.add(record_id)
                    before = {e["entity_id"]: e.get("official_id") for e in record.get("entities", [])}
                    resolve_exact_legal_entities(record)
                    changed = [e for e in record.get("entities", [])
                               if not before[e["entity_id"]] and e.get("official_id")]
                    if not changed:
                        continue
                    provisions += sum(e["entity_type"] == "LegalProvision" for e in changed)
                    documents += sum(e["entity_type"] == "LegalDocument" for e in changed)
                    record.setdefault("notes", []).append("재처리: 유일한 조항 색인·문서 판본 일치 후보만 공식 키 부여")
                    out.write(json.dumps(record, ensure_ascii=False) + "\n")
                    written += 1
    missing = ids - found
    if missing:
        raise ValueError(f"원본 추출에서 대상 레코드 {len(missing)}개를 찾지 못함")
    return {"selected_records": len(found), "written_records": written,
            "mapped_provisions": provisions, "mapped_documents": documents}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, nargs="+", required=True)
    parser.add_argument("--rejects", "--candidates", dest="candidates", type=Path, required=True,
                        help="로더 reject JSONL (또는 선별 후보 JSONL)의 record_id")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out in args.input:
        parser.error("출력 파일은 입력 파일과 달라야 합니다")
    print(json.dumps(reprocess(args.input, args.candidates, args.out), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
