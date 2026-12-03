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
  python -m src.data_extraction.pipeline --stratified 5 --mock-llm --out o.jsonl  # 층화 샘플(유형·문서별 5건)

청크 읽기는 src/data_chunking/chunk_store 를 거친다. 분리 파일(text_chunks.jsonl, records/)이 있으면
필요한 파일만 열고, 없으면 원본 structured_chunks.jsonl 을 읽는다. --jsonl 을 주면 그 파일만 읽는다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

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
from src.data_chunking import chunk_store as CS

DEFAULT_JSONL = "data/data_chunking/structured_chunks.jsonl"


def iter_chunks(path: Path | None, document_id: str | None, chunk_types: set[str] | None, limit: int,
                chunk_id: str | None = None):
    if path is None:   # 기본: 청크 저장소(분리 파일 우선)
        yield from CS.iter_chunks(document_id=document_id, chunk_id=chunk_id, chunk_types=chunk_types, limit=limit)
        return
    n = 0
    # 프리필터(큰 파일에서 json.loads 를 줄이기 위함). 재직렬화로 공백이 끼어도 맞도록 값만 본다.
    needle = f'"{chunk_id}"' if chunk_id else (f'"{document_id}"' if document_id else None)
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
            if chunk_id and rec.get("chunk_id") != chunk_id:
                continue
            if chunk_types and rec.get("chunk_type") not in chunk_types:
                continue
            yield rec
            n += 1
            if limit and n >= limit:
                return


FAIL_MARKERS = ("LLM NER/RE 실패", "OCR 검증 실패")


def is_failed(rec: dict) -> bool:
    """LLM 호출이 실패해 빈/규칙 결과로 대체된 레코드인가(--resume 때 다시 추출)."""
    return any(m in note for note in rec.get("notes", []) for m in FAIL_MARKERS)


def load_done(path: Path) -> tuple[set[str], list[str]]:
    """기존 출력에서 성공한 레코드 줄과 그 chunk_id 를 읽는다. 실패 레코드는 버려 다시 추출한다."""
    done: set[str] = set()
    kept: list[str] = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except Exception:  # 중단으로 잘린 마지막 줄
                continue
            if is_failed(rec):
                continue
            done.add(rec["source"]["chunk_id"])
            kept.append(line if line.endswith("\n") else line + "\n")
    return done, kept


def load_rejected_chunk_ids(path: Path) -> set[str]:
    """로더 reject JSONL에서 재추출할 청크를 중복 없이 고른다."""
    ids = set()
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                row = json.loads(line)
                if row.get("chunk_id"):
                    ids.add(row["chunk_id"])
    return ids


def bounded_map(pool, fn, items, window: int):
    """입력 순서를 지키며 병렬 실행. 동시에 대기하는 작업을 window 개로 제한해 큰 입력도 메모리에 다 올리지 않는다."""
    pending = deque()
    for item in items:
        pending.append(pool.submit(fn, item))
        if len(pending) >= window:
            yield pending.popleft().result()
    while pending:
        yield pending.popleft().result()


class UsageClient:
    """OpenAI 클라이언트를 감싸 chat.completions.create 의 토큰 사용량을 스레드 안전하게 누적한다."""

    def __init__(self, client):
        self._client = client
        self._lock = Lock()
        self.usage: Counter = Counter()
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        resp = self._client.chat.completions.create(**kwargs)
        u = getattr(resp, "usage", None)
        with self._lock:
            self.usage["calls"] += 1
            if u is not None:
                self.usage["prompt_tokens"] += u.prompt_tokens or 0
                self.usage["completion_tokens"] += u.completion_tokens or 0
        return resp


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
    ap.add_argument("--jsonl", default=None, type=Path, help=f"이 파일만 읽음(기본: 청크 저장소, 원본={DEFAULT_JSONL})")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--document-id", default=None, help="문서 ID. 쉼표로 여러 개(--limit 은 문서마다 적용)")
    ap.add_argument("--routes", default=None,
                    help="쉼표구분 경로 필터(structured,legal,ocr_caption,llm_nerre). 다른 경로 청크는 출력하지 않음")
    ap.add_argument("--workers", type=int, default=1, help="병렬 추출 스레드 수(LLM 경로용)")
    ap.add_argument("--resume", action="store_true",
                    help="--out 이 있으면 성공한 청크는 건너뛰고 이어서 추가. LLM 실패 레코드는 다시 추출")
    ap.add_argument("--chunk-types", default=None, help="쉼표구분 필터(예: case,record)")
    ap.add_argument("--chunk-id", default=None, help="청크 하나만 추출(예: e25157ee2a78cbf1:R005006)")
    ap.add_argument("--rejects", type=Path, default=None,
                    help="로더 reject JSONL의 chunk_id에 해당하는 청크만 재추출")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--stratified", type=int, default=0,
                    help="층화 샘플: chunk_type 별(record 는 문서별) N건. 무작위 --limit 은 거의 전부 record 가 된다")
    ap.add_argument("--stratify-by", choices=["chunk_type", "document_id", "chunk_type+document_id"], default="chunk_type")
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
            client = UsageClient(OpenAI(max_retries=5))

    chunk_types = set(args.chunk_types.split(",")) if args.chunk_types else None
    routes = set(args.routes.split(",")) if args.routes else None
    document_ids = args.document_id.split(",") if args.document_id else [None]
    rejected_chunk_ids = load_rejected_chunk_ids(args.rejects) if args.rejects else None

    # 스키마 검증기
    import jsonschema
    schema = json.loads(Path("data/data_extraction/extraction_result.schema.json").read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)

    route_counts: Counter = Counter()
    stats = Counter()
    schema_errors = []

    args.out.parent.mkdir(parents=True, exist_ok=True)
    done: set[str] = set()
    if args.resume and args.out.exists():
        done, kept = load_done(args.out)
        args.out.write_text("".join(kept), encoding="utf-8")   # 실패·잘린 줄을 빼고 다시 쓴 뒤 이어 쓴다

    def all_chunks():
        if args.stratified:
            yield from CS.stratified_sample(args.stratified, by=args.stratify_by, chunk_types=chunk_types)
            return
        for doc_id in document_ids:
            yield from iter_chunks(args.jsonl, doc_id, chunk_types, args.limit, args.chunk_id)

    def routed():
        for chunk in all_chunks():
            if rejected_chunk_ids is not None and chunk["chunk_id"] not in rejected_chunk_ids:
                continue
            stats["chunks"] += 1
            if chunk["chunk_id"] in done:
                stats["resumed_skip"] += 1
                continue
            route = R.route(chunk)
            route_counts[route] += 1
            if routes and route not in routes:
                stats["route_filtered"] += 1
                continue
            yield chunk, route

    def extract_one(item):
        chunk, route = item
        if route == "structured":
            return SM.extract(chunk)
        if route == "legal":
            return L.from_law_chunk(chunk)
        if route == "ocr_caption":
            return handle_ocr_caption(chunk, client, model, use_llm)
        if route == "llm_nerre":
            return NR.extract(chunk, client=client, model=model, mock=not use_llm)
        return None

    started = time.monotonic()
    pool = ThreadPoolExecutor(max_workers=args.workers) if args.workers > 1 else None
    with args.out.open("a" if args.resume else "w", encoding="utf-8") as out:
        results = (bounded_map(pool, extract_one, routed(), window=args.workers * 4) if pool
                   else map(extract_one, routed()))
        for rec in results:
            stats["processed"] += 1
            if stats["processed"] % 200 == 0:
                out.flush()
                usage = dict(client.usage) if isinstance(client, UsageClient) else {}
                print(f"[진행] {stats['processed']}건 처리, {time.monotonic() - started:.0f}초, "
                      f"LLM 실패 {stats['llm_failed']}, {usage}", file=sys.stderr, flush=True)
            if rec is None:
                stats["no_output"] += 1
                continue
            if is_failed(rec):
                stats["llm_failed"] += 1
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
    if pool:
        pool.shutdown()

    summary = {
        "llm_mode": (f"llm:{model}" if use_llm else ("mock" if args.mock_llm else "no-llm")),
        "chunks_read": stats["chunks"],
        "resumed_skip": stats["resumed_skip"],
        "route_counts": dict(route_counts),
        "route_filtered": stats["route_filtered"],
        "llm_failed": stats["llm_failed"],
        "llm_usage": dict(client.usage) if isinstance(client, UsageClient) else {},
        "elapsed_sec": round(time.monotonic() - started, 1),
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
