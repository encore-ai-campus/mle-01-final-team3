"""지식 추출 품질 검증용 층화 표본(라우터 경로별)을 만든다.

- structured: data/data_chunking/records/<document_id>.jsonl 중 구조화 매퍼가 있는 데이터셋을 돌아가며 10건(각 파일 앞 50,000행 중 무작위).
  4.4GB 전수 스캔을 피하려고 앞부분만 본다 → 파일 뒤쪽 레코드는 표본에 들어가지 않는다(검증 보고서에 한계로 기록).
- legal / ocr_caption / llm_nerre: text_chunks.jsonl 전체(18,263행)를 라우팅해 경로별 저수지 표집 10건.
- skip 경로(짧은 텍스트)는 추출 대상이 아니므로 제외.
시드 고정(20261201) → 다시 돌려도 같은 표본.

사용: python scripts/build_extraction_eval_sample.py --per-route 10
출력: data/data_evaluation/extraction_eval/sample_chunks.jsonl
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_chunking import chunk_store as CS  # noqa: E402
from src.data_extraction import router as R  # noqa: E402

OUT_DIR = ROOT / "data" / "data_evaluation" / "extraction_eval"
SEED = 20261201
RECORD_HEAD = 50_000


def sample_records(rng: random.Random, per_route: int, exclude: frozenset = frozenset()) -> list[dict]:
    """데이터셋마다 최대 per_route 건 저수지 표집 후, 데이터셋을 돌아가며 per_route 건을 채운다."""
    files = sorted((ROOT / "data" / "data_chunking" / "records").glob("*.jsonl"))
    per_file: list[list[dict]] = []
    for path in files:
        bucket, n = [], 0
        with path.open(encoding="utf-8") as fh:
            for i, line in enumerate(fh):
                if i >= RECORD_HEAD:
                    break
                chunk = json.loads(line)
                if chunk["chunk_id"] in exclude or R.route(chunk) != "structured":
                    continue  # 매퍼가 없는 데이터셋은 구조화 경로가 아니다
                n += 1
                if len(bucket) < per_route:
                    bucket.append(chunk)
                else:
                    j = rng.randrange(n)
                    if j < per_route:
                        bucket[j] = chunk
        if bucket:
            rng.shuffle(bucket)
            per_file.append(bucket)
    picks: list[dict] = []
    while len(picks) < per_route and any(per_file):
        for bucket in per_file:
            if bucket and len(picks) < per_route:
                picks.append(bucket.pop())
    return picks


def sample_text(rng: random.Random, per_route: int, exclude: frozenset = frozenset()) -> list[dict]:
    seen: Counter = Counter()
    buckets: dict[str, list[dict]] = defaultdict(list)
    with CS.TEXT_PATH.open(encoding="utf-8") as fh:
        for line in fh:
            chunk = json.loads(line)
            if chunk.get("table_role") == "parent" or chunk["chunk_id"] in exclude:
                continue
            route = R.route(chunk)
            if route in ("skip", "structured"):
                continue
            seen[route] += 1
            bucket = buckets[route]
            if len(bucket) < per_route:
                bucket.append(chunk)
            else:
                j = rng.randrange(seen[route])
                if j < per_route:
                    bucket[j] = chunk
    return [c for route in sorted(buckets) for c in buckets[route]]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--per-route", type=int, default=10)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--out", type=Path, default=OUT_DIR / "sample_chunks.jsonl")
    ap.add_argument("--exclude", type=Path, nargs="*", default=[],
                    help="이 표본 파일들의 청크는 뽑지 않는다(개발용 표본과 겹치지 않는 홀드아웃 표본용)")
    args = ap.parse_args()
    exclude = frozenset(json.loads(l)["chunk_id"] for f in args.exclude
                        for l in f.read_text(encoding="utf-8").splitlines() if l.strip())
    rng = random.Random(args.seed)
    chunks = sample_records(rng, args.per_route, exclude) + sample_text(rng, args.per_route, exclude)
    out = args.out if args.out.is_absolute() else ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for c in chunks:
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(json.dumps({"out": str(out.relative_to(ROOT)), "chunks": len(chunks),
                      "routes": Counter(R.route(c) for c in chunks)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
