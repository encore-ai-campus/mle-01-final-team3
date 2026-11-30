"""지식 추출 파이프라인 오케스트레이터.

흐름: 청크 읽기 → 라우팅 → 경로별 추출 → 스키마 검증 → JSONL 출력 + 요약.

경로:
  structured  → structured_mapper (결정론)
  legal       → legal_parser (결정론)
  ocr_caption → pattern_extractor (규칙) + llm_verify (LLM 검증)
  llm_nerre   → llm_ner_re (풀 LLM)

LLM: .env 의 OPENAI_API_KEY 를 load_dotenv 로 읽는다. OPENAI_MODEL 기본 gpt-4o-mini.
  --no-llm    : LLM 경로를 돌리지 않음(결정론 경로만; ocr/llm_nerre 는 규칙결과/빈결과).
  --mock-llm  : LLM 대신 결정론 대체(키 불필요, 배선·스키마 검증용).

실행 예:
  python -m src.data_extraction.pipeline --limit 300 --out out.jsonl            # 샘플, LLM 포함
  python -m src.data_extraction.pipeline --document-id fc1959b68d6d1e90 --out o.jsonl
  python src/data_extraction/pipeline.py --limit 500 --mock-llm --out o.jsonl   # 키 없이
"""
from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from pathlib import Path

# 패키지/스크립트 양쪽 실행 지원
try:
    from . import common as C
    from . import router as R
    from . import structured_mapper as SM
    from . import legal_parser as L
    from . import pattern_extractor as PE
    from . import llm_verify as LV
    from . import llm_ner_re as NR
except ImportError:  # 스크립트로 직접 실행할 때
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from src.data_extraction import common as C, router as R, structured_mapper as SM
    from src.data_extraction import legal_parser as L, pattern_extractor as PE
    from src.data_extraction import llm_verify as LV, llm_ner_re as NR

DEFAULT_JSONL = "data/data_chunking/structured_chunks.jsonl"


def iter_chunks(path: Path, document_id: str | None, chunk_types: set[str] | None, limit: int):
    n = 0
    # 프리필터(큰 파일에서 json.loads 를 줄이기 위함). 재직렬화로 공백이 끼어도 맞도록 값만 본다.
    needle = f'"{document_id}"' if document_id else None
    with path.open(encoding="utf-8") as f:
        for line in f:
            if needle and needle not in line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if document_id and rec.get("document_id") != document_id:
                continue
            if chunk_types and rec.get("chunk_type") not in chunk_types:
                continue
            yield rec
            n += 1
            if limit and n >= limit:
                return


def handle_ocr_caption(chunk, client, model, use_llm) -> dict | None:
    rec = PE.extract_from_chunk(chunk)
    if rec is None:
        return None
    candidates = [e["mention"] for e in rec["entities"] if e["entity_type"] == "AdvertisementClaim"]
    if not candidates:
        return rec
    src_text = LV.record_source_text(rec)
    try:
        resp = (LV.verify_with_llm(client, model, src_text, candidates) if use_llm
                else LV.verify_mock(src_text, candidates))
        vmap = {v.candidate: v for v in resp.verdicts if v.candidate in set(candidates)}
        rec = LV.apply_verdicts(rec, vmap)
    except Exception as exc:  # noqa: BLE001
        rec.setdefault("notes", []).append(f"OCR 검증 실패, 규칙 결과 유지: {type(exc).__name__}")
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description="지식 추출 파이프라인")
    ap.add_argument("--jsonl", default=DEFAULT_JSONL, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--document-id", default=None)
    ap.add_argument("--chunk-types", default=None, help="쉼표구분 필터(예: case,record)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--mock-llm", action="store_true")
    ap.add_argument("--model", default="")
    args = ap.parse_args()

    # LLM 설정
    use_llm = not (args.no_llm or args.mock_llm)
    client = None
    model = args.model
    if use_llm:
        try:
            from dotenv import load_dotenv
            load_dotenv()
        except Exception:
            pass
        if not os.environ.get("OPENAI_API_KEY"):
            print("[경고] OPENAI_API_KEY 없음 → --mock-llm 으로 대체 실행합니다.")
            use_llm = False
        else:
            model = model or os.environ.get("OPENAI_MODEL") or "gpt-4o-mini"
            from openai import OpenAI
            client = OpenAI()

    chunk_types = set(args.chunk_types.split(",")) if args.chunk_types else None

    # 스키마 검증기
    import jsonschema
    schema = json.loads(Path("data/data_extraction/extraction_result.schema.json").read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)

    route_counts: Counter = Counter()
    stats = Counter()
    schema_errors = []

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as out:
        for chunk in iter_chunks(args.jsonl, args.document_id, chunk_types, args.limit):
            stats["chunks"] += 1
            route = R.route(chunk)
            route_counts[route] += 1
            if route == "structured":
                rec = SM.extract(chunk)
            elif route == "legal":
                rec = L.from_law_chunk(chunk)
            elif route == "ocr_caption":
                rec = handle_ocr_caption(chunk, client, model, use_llm)
            elif route == "llm_nerre":
                rec = NR.extract(chunk, client=client, model=model, mock=not use_llm)
            else:
                rec = None
            if rec is None:
                stats["no_output"] += 1
                continue
            errs = list(validator.iter_errors(rec))
            if errs:
                stats["schema_invalid"] += 1
                if len(schema_errors) < 5:
                    schema_errors.append((rec["extraction_id"], errs[0].message))
            else:
                stats["schema_valid"] += 1
            stats["entities"] += len(rec["entities"])
            stats["relationships"] += len(rec["relationships"])
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")

    summary = {
        "llm_mode": (f"llm:{model}" if use_llm else ("mock" if args.mock_llm else "no-llm")),
        "chunks_read": stats["chunks"],
        "route_counts": dict(route_counts),
        "records_written": stats["schema_valid"] + stats["schema_invalid"],
        "no_output": stats["no_output"],
        "schema_valid": stats["schema_valid"],
        "schema_invalid": stats["schema_invalid"],
        "entities": stats["entities"],
        "relationships": stats["relationships"],
        "out": str(args.out),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if schema_errors:
        print("schema errors (up to 5):")
        for eid, msg in schema_errors:
            print(f"  [{eid}] {msg}")


if __name__ == "__main__":
    main()
