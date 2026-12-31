"""기존 벡터 색인을 재사용해 새 청크만 임베딩한 새 색인 버전을 만든다.

전체 재계산(이 PC CPU 기준 약 5시간) 대신, 임베딩에 들어가는 글자(index_text: 문서 제목 | 조 제목 | 위치 + 본문)가
예전과 한 글자도 같은 청크는 예전 벡터를 그대로 쓰고, 새 청크나 글자가 달라진 청크만 계산한다.

- 예전 글자는 예전 색인의 문서 목록 스냅숏과 예전 청크 파일(--old-chunk-path, SHA-256 이 예전 색인 manifest 와 같아야 함)로 다시 만든다.
- 새 색인의 이름·파일 구성·manifest 는 build_dense_index 와 같아서 DenseRetriever.load 검증을 그대로 통과한다.
- manifest.build.reuse 에 재사용·새 계산 건수와 예전 색인 버전을 남긴다.

사용:
  python scripts/extend_dense_index.py --old-index tmp/retrieval/dense/<예전 버전> --old-chunk-path <예전 text_chunks.jsonl>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.data_chunking import chunk_store as CS  # noqa: E402
from src.retrieval import dense_index as D  # noqa: E402
from src.retrieval.bm25_retriever import annex_row_headings, file_sha256, index_text, load_titles  # noqa: E402
from src.retrieval.corpus import corpus_body_sha256, load_index_chunks  # noqa: E402
from src.retrieval.document_status import REGISTRY_PATH, STATUS_PATH, load_temporal_metadata  # noqa: E402
from src.retrieval.embedder import SentenceTransformerEmbedder  # noqa: E402


def texts_for(chunks: list[dict], registry: Path) -> dict[str, str]:
    titles = load_titles(registry)
    headings = {c["chunk_id"]: c.get("text") or "" for c in chunks if c.get("chunk_type") == "article"}
    annex = annex_row_headings(chunks)
    return {c["chunk_id"]: index_text(c, titles, headings, annex) for c in chunks}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--old-index", type=Path, required=True)
    ap.add_argument("--old-chunk-path", type=Path, required=True)
    ap.add_argument("--out-root", type=Path, default=D.INDEX_ROOT)
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--num-threads", type=int, default=8)
    args = ap.parse_args()

    old_manifest = json.loads((args.old_index / "manifest.json").read_text(encoding="utf-8"))
    try:
        D._check_corpus(old_manifest, args.old_chunk_path, "예전 색인")
    except ValueError as exc:
        raise SystemExit(f"예전 청크 파일이 예전 색인과 다르다: {exc}")
    old_ids = json.loads((args.old_index / "chunk_ids.json").read_text(encoding="utf-8"))
    old_vectors = np.load(args.old_index / "embeddings.npy", allow_pickle=False)
    old_row = {cid: i for i, cid in enumerate(old_ids)}

    old_chunks = load_index_chunks(args.old_chunk_path)
    new_chunks = load_index_chunks(CS.TEXT_PATH)
    old_text = texts_for(old_chunks, args.old_index / "document_registry.csv")
    new_text = texts_for(new_chunks, REGISTRY_PATH)

    reuse, encode = [], []
    for i, c in enumerate(new_chunks):
        cid = c["chunk_id"]
        (reuse if cid in old_row and old_text.get(cid) == new_text[cid] else encode).append(i)
    print(f"재사용 {len(reuse)} · 새로 계산 {len(encode)}", flush=True)

    model_cfg = old_manifest["model"]
    embedder = SentenceTransformerEmbedder(model_name=model_cfg["name"], revision=model_cfg["revision"],
                                           max_seq_length=model_cfg["max_seq_length"], num_threads=args.num_threads)
    if D._model(embedder) != model_cfg:
        raise SystemExit("임베딩 모델 설정이 예전 색인과 다르다")

    vectors = np.zeros((len(new_chunks), model_cfg["dim"]), dtype=np.float32)
    for i in reuse:
        vectors[i] = old_vectors[old_row[new_chunks[i]["chunk_id"]]]
    t0 = time.perf_counter()
    started = datetime.now(timezone.utc).isoformat()
    step = 256
    for s in range(0, len(encode), step):
        part = encode[s:s + step]
        vectors[part] = embedder.encode_documents([new_text[new_chunks[i]["chunk_id"]] for i in part],
                                                  batch_size=args.batch_size)
        done = s + len(part)
        elapsed = time.perf_counter() - t0
        print(f"{done}/{len(encode)}  {elapsed:.0f}s  남은 시간 약 {elapsed / done * (len(encode) - done):.0f}s", flush=True)
    encoding_seconds = time.perf_counter() - t0
    D._validate_vectors(vectors, len(new_chunks), model_cfg["dim"])

    load_temporal_metadata(STATUS_PATH)
    snapshots = {"document_registry.csv": REGISTRY_PATH.read_bytes(), "document_status.csv": STATUS_PATH.read_bytes()}
    metadata = dict(zip(("registry_sha256", "status_sha256"), (hashlib.sha256(b).hexdigest() for b in snapshots.values())))
    ids = [c["chunk_id"] for c in new_chunks]
    corpus_sha = file_sha256(CS.TEXT_PATH)
    body_sha = corpus_body_sha256(CS.TEXT_PATH)   # 새 색인은 body-v1: 날짜만 바뀌면 다시 만들지 않는다
    version = D._version_body(model_cfg, body_sha, metadata["registry_sha256"], ids, False)
    out = args.out_root / version
    if (out / "manifest.json").exists():
        raise SystemExit(f"이미 있는 색인: {out}")
    out.mkdir(parents=True, exist_ok=True)
    for name, data in snapshots.items():
        (out / name).write_bytes(data)
    with (out / "embeddings.npy").open("wb") as fh:
        np.save(fh, vectors, allow_pickle=False)
    D._json(out / "chunk_ids.json", ids)
    truncated = [ids[i] for i in encode if embedder.count_tokens(new_text[ids[i]]) > embedder.max_seq_length]
    truncated += [cid for cid in old_manifest.get("truncated_chunk_ids", []) if cid in set(ids[i] for i in reuse)]
    manifest = {
        "index_version": version, "model": model_cfg,
        "corpus": {"chunk_path": str(CS.TEXT_PATH), "sha256": corpus_sha, "chunk_count": len(ids),
                   "rule": "RETRIEVAL_CHUNK_TYPES and table_role not in (parent, figure)",
                   "identity": D.IDENTITY_BODY, "body_sha256": body_sha},
        "metadata": metadata, "index_text_format": D.INDEX_TEXT_FORMAT, "selection_sha256": D._digest(ids),
        "dates": D._dates_record(CS.TEXT_PATH, STATUS_PATH),
        "truncated_count": len(truncated), "truncated_chunk_ids": truncated,
        "build": {"started_at": started, "finished_at": datetime.now(timezone.utc).isoformat(),
                  "seconds": encoding_seconds, "device": getattr(embedder, "device", "cpu"),
                  "batch_size": args.batch_size, "num_threads": args.num_threads, "shard_size": None,
                  "encoding_seconds": encoding_seconds, "encoded_chunk_count": len(encode),
                  "reuse": {"from_index_version": old_manifest["index_version"], "reused_chunk_count": len(reuse),
                            "rule": "index_text 가 예전과 같은 청크만 예전 벡터 재사용"}},
        "embeddings_sha256": file_sha256(out / "embeddings.npy"),
        "chunk_ids_sha256": file_sha256(out / "chunk_ids.json"),
    }
    D._json(out / "manifest.json", manifest)
    D.DenseRetriever.load(out, embedder=embedder)   # build_dense_index 결과와 같은 검증
    print(json.dumps({"out": str(out), "reused": len(reuse), "encoded": len(encode),
                      "seconds": round(encoding_seconds)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
