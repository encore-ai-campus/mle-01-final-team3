"""Build offline KURE indexes: --smoke 500, --smoke-eval, or --full."""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.data_chunking import chunk_store as CS
from src.retrieval.corpus import load_index_chunks
from src.retrieval.bm25_retriever import file_sha256
from src.retrieval.dense_index import INDEX_ROOT, build_dense_index
from src.retrieval.embedder import KURE_MODEL, KURE_REVISION, SentenceTransformerEmbedder

EVAL_PATH = CS.ROOT / "data" / "data_evaluation" / "검색_평가셋_5건.jsonl"


def select_smoke_eval(chunks, eval_path=EVAL_PATH, sample_size=1000):
    valid = {c["chunk_id"] for c in chunks}
    answers = set()
    with eval_path.open(encoding="utf-8") as fh:
        for line in fh:
            answer = json.loads(line).get("answer", {})
            answers.update(answer.get("relevant_chunk_ids") or [])
            answers.update(answer.get("allowed_answer_chunk_ids") or [])
    answers &= valid
    remaining = [c["chunk_id"] for c in chunks if c["chunk_id"] not in answers]
    answers.update(random.Random(20261201).sample(remaining, min(sample_size, len(remaining))))
    return [c["chunk_id"] for c in chunks if c["chunk_id"] in answers]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    modes = ap.add_mutually_exclusive_group(required=True)
    modes.add_argument("--smoke", type=int)
    modes.add_argument("--smoke-eval", action="store_true")
    modes.add_argument("--full", action="store_true")
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--shard-size", type=int, default=2048)
    ap.add_argument("--num-threads", type=int, default=8)
    ap.add_argument("--device", choices=("cpu", "cuda"), default="cpu",
                    help="임베딩 실행 장치. GPU 색인에서는 cuda를 지정한다")
    ap.add_argument("--chunk-path", type=Path, default=CS.TEXT_PATH)
    ap.add_argument("--out-root", type=Path, default=INDEX_ROOT)
    ap.add_argument("--eval-path", type=Path, default=EVAL_PATH)
    ap.add_argument("--allow-long-run", action="store_true", help="D12: explicit approval for an estimate over 10 minutes")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    chunks = load_index_chunks(args.chunk_path)
    benchmark_path = args.out_root / "smoke_benchmark.json"
    if args.full and not args.allow_long_run:
        if not benchmark_path.exists():
            ap.error("run --smoke 500 first to estimate full embedding time (design D12)")
        benchmark = json.loads(benchmark_path.read_text(encoding="utf-8"))
        expected_model = {"name": KURE_MODEL, "revision": KURE_REVISION, "dim": 1024,
                          "max_seq_length": 1024, "pooling": "cls", "normalized": True}
        if (benchmark.get("corpus_sha256") != file_sha256(args.chunk_path)
                or benchmark.get("model") != expected_model
                or benchmark.get("batch_size") != args.batch_size
                or benchmark.get("num_threads") != args.num_threads):
            ap.error("smoke benchmark configuration differs; rerun --smoke 500 with the current corpus/model/batch/threads")
        if benchmark.get("measurement") != "cumulative_shards":
            ap.error("smoke benchmark lacks cumulative shard timings; rerun smoke or explicitly approve the long run")
        if benchmark["estimated_full_seconds"] > 600:
            ap.error(f"estimated {benchmark['estimated_full_seconds'] / 60:.1f} minutes; D12 requires approval and --allow-long-run")
    embedder = SentenceTransformerEmbedder(num_threads=args.num_threads, device=args.device)
    ids = select_smoke_eval(chunks, args.eval_path) if args.smoke_eval else None
    t0 = time.perf_counter()
    out = build_dense_index(embedder=embedder, chunk_path=args.chunk_path, out_root=args.out_root,
                            batch_size=args.batch_size, shard_size=args.shard_size, limit=args.smoke, chunk_ids=ids)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    elapsed = time.perf_counter() - t0
    count = manifest["corpus"]["chunk_count"]
    # Use recorded encoding duration if this immutable index was reused.
    seconds = manifest["build"].get("encoding_seconds")
    if seconds is None:
        # Old indexes without per-shard timings are usable for search, but do
        # not provide trustworthy resumed-build throughput for D12 approval.
        print("No cumulative encoding timings; benchmark is unavailable. Search index is ready.")
        return 0
    rate = count / seconds
    estimate = len(chunks) / rate
    print(f"index: {out}\n{rate:.2f} chunks/s; full {len(chunks)} chunks estimated {estimate:.1f}s ({estimate/60:.1f}min)")
    if args.smoke is not None:
        benchmark_path.write_text(json.dumps({"index_version": out.name, "chunks_per_second": rate,
                                              "estimated_full_seconds": estimate, "measured_seconds": seconds,
                                              "corpus_sha256": manifest["corpus"]["sha256"],
                                              "model": manifest["model"], "batch_size": args.batch_size,
                                              "num_threads": args.num_threads,
                                              "measurement": "cumulative_shards"}, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
