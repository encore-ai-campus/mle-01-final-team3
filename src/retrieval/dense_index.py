"""Versioned NumPy exact-cosine indexes with resumable, verified shards."""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import numpy as np

from src.data_chunking import chunk_store as CS
from src.retrieval.bm25_retriever import (
    ROOT, SearchHit, annex_row_headings, candidate_indices, file_sha256, index_text, load_titles, make_hit, validate_k,
)
from src.retrieval.corpus import load_index_chunks
from src.retrieval.document_status import REGISTRY_PATH, STATUS_PATH, load_status, load_temporal_metadata
from src.retrieval.embedder import Embedder, SentenceTransformerEmbedder
from src.retrieval.vector_backend import VectorBackend, make_backend

INDEX_ROOT = ROOT / "tmp" / "retrieval" / "dense"


def _json(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _model(embedder):
    return {"name": embedder.name, "revision": embedder.revision, "dim": embedder.dim,
            "max_seq_length": embedder.max_seq_length, "pooling": "cls", "normalized": True}


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


INDEX_TEXT_FORMAT = "ctx-v2-annex-heading"


def _version(model, corpus_sha, metadata, ids, smoke, text_format=INDEX_TEXT_FORMAT):
    metadata_hash = hashlib.sha256((metadata["registry_sha256"] + metadata["status_sha256"]).encode("ascii")).hexdigest()
    version = (f"dense-{model['name'].split('/')[-1].lower()}-{model['revision'][:8]}-"
               f"{corpus_sha[:12]}-{text_format}-noparent-meta-{metadata_hash[:12]}-cfg-{_digest(model)[:12]}")
    if smoke:
        version += f"-smoke-{len(ids)}-{_digest(ids)[:12]}"
    return version


def _same_text_sha(path, expected):
    """파일 SHA-256을 비교하며 LF와 CRLF 줄바꿈 차이를 허용한다."""
    data = Path(path).read_bytes()
    lf = data.replace(b"\r\n", b"\n")
    crlf = lf.replace(b"\n", b"\r\n")

    return expected in (
        hashlib.sha256(data).hexdigest(),
        hashlib.sha256(lf).hexdigest(),
        hashlib.sha256(crlf).hexdigest(),
    )


def _validate_vectors(vectors, n, dim):
    if vectors.dtype != np.float32 or vectors.shape != (n, dim):
        raise ValueError(f"invalid embedding dtype/shape: {vectors.dtype} {vectors.shape}, expected {(n, dim)}")
    if not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-3, rtol=0):
        raise ValueError("embeddings must be finite and L2 normalized")


def build_dense_index(*, embedder: Embedder, chunk_path: Path = CS.TEXT_PATH, out_root: Path = INDEX_ROOT,
                      batch_size: int = 32, shard_size: int = 2048, limit: int | None = None,
                      chunk_ids: list[str] | None = None, registry_path: Path = REGISTRY_PATH,
                      status_path: Path = STATUS_PATH) -> Path:
    for value in (batch_size, shard_size):
        validate_k(value)
    if limit is not None:
        validate_k(limit)
    if limit is not None and chunk_ids is not None:
        raise ValueError("limit and chunk_ids cannot be used together")
    all_chunks = load_index_chunks(chunk_path)
    chunks = all_chunks
    if chunk_ids is not None:
        wanted = set(chunk_ids)
        if len(wanted) != len(chunk_ids) or wanted - {c["chunk_id"] for c in all_chunks}:
            raise ValueError("chunk_ids contains duplicates or unknown IDs")
        chunks = [c for c in all_chunks if c["chunk_id"] in wanted]
    elif limit is not None:
        chunks = all_chunks[:limit]
    if not chunks:
        raise ValueError("cannot build an empty retrieval index")
    load_temporal_metadata(status_path)  # Reject legacy/incomplete metadata before encoding.
    snapshots = {"document_registry.csv": registry_path.read_bytes(), "document_status.csv": status_path.read_bytes()}
    hashes = [hashlib.sha256(data).hexdigest() for data in snapshots.values()]
    metadata = dict(zip(("registry_sha256", "status_sha256"), hashes))
    model = _model(embedder)
    corpus_sha = file_sha256(chunk_path)
    ids = [c["chunk_id"] for c in chunks]
    version = _version(model, corpus_sha, metadata, ids, limit is not None or chunk_ids is not None)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", version):
        raise ValueError("model configuration produces an invalid index version")
    out = out_root / version
    if (out / "manifest.json").exists():
        DenseRetriever.load(out, embedder=embedder, chunk_path=chunk_path)
        return out  # Completed versions are immutable, including build timestamps.
    out.mkdir(parents=True, exist_ok=True)
    for name, data in snapshots.items():
        destination = out / name
        if destination.exists() and destination.read_bytes() != data:
            raise ValueError("metadata snapshot mismatch on resume")
        if not destination.exists():
            destination.write_bytes(data)
    titles = load_titles(out / "document_registry.csv")
    headings = {c["chunk_id"]: c.get("text") or "" for c in all_chunks if c.get("chunk_type") == "article"}
    annex_headings = annex_row_headings(all_chunks)
    texts = [index_text(c, titles, headings, annex_headings) for c in chunks]
    truncated = [c["chunk_id"] for c, text in zip(chunks, texts)
                 if embedder.count_tokens(text) > embedder.max_seq_length]
    started = datetime.now(timezone.utc).isoformat()
    t0 = time.perf_counter()
    shards_dir = out / "shards"
    shards_dir.mkdir(exist_ok=True)
    arrays = []
    encoding_seconds = 0.0
    shard_count = (len(chunks) + shard_size - 1) // shard_size
    for shard_no, start in enumerate(range(0, len(chunks), shard_size)):
        path = shards_dir / f"shard_{shard_no:05d}.npy"
        id_path = path.with_suffix(".ids.json")
        hash_path = path.with_suffix(".sha256")
        metrics_path = path.with_suffix(".metrics.json")
        shard_ids = ids[start:start + shard_size]
        shard = None
        if path.exists() and id_path.exists() and hash_path.exists() and metrics_path.exists():
            try:
                if _read(id_path) == shard_ids and hash_path.read_text() == file_sha256(path):
                    shard = np.load(path, allow_pickle=False)
                    _validate_vectors(shard, len(shard_ids), embedder.dim)
                    metrics = _read(metrics_path)
                    if (metrics["chunk_count"] != len(shard_ids) or metrics["encoding_seconds"] <= 0
                            or not np.isfinite(metrics["encoding_seconds"])):
                        shard = None
            except (ValueError, OSError, KeyError, TypeError):
                shard = None
        reused = shard is not None
        ts = time.perf_counter()
        if shard is None:
            shard = embedder.encode_documents(texts[start:start + shard_size], batch_size=batch_size)
            metrics = {"chunk_count": len(shard_ids), "encoding_seconds": max(time.perf_counter()-ts, 1e-9)}
            try:
                _validate_vectors(shard, len(shard_ids), embedder.dim)
            except ValueError as exc:
                raise RuntimeError(str(exc)) from exc
            temp = path.with_suffix(".tmp")
            with temp.open("wb") as fh:
                np.save(fh, shard, allow_pickle=False)
            temp.replace(path)
            _json(id_path, shard_ids)
            hash_path.write_text(file_sha256(path), encoding="ascii")
            _json(metrics_path, metrics)
        encoding_seconds += metrics["encoding_seconds"]
        arrays.append(shard)
        done = min(start + shard_size, len(chunks))
        elapsed = time.perf_counter() - t0
        remaining = elapsed / done * (len(chunks) - done)
        print(f"shard {shard_no + 1}/{shard_count}  {len(shard_ids)} chunks  {time.perf_counter()-ts:.1f}s"
              f"  {done}/{len(chunks)}  remaining {remaining:.0f}s  reused={reused}", flush=True)
    vectors = np.concatenate(arrays, axis=0)
    _validate_vectors(vectors, len(chunks), embedder.dim)
    temp = out / "embeddings.tmp"
    with temp.open("wb") as fh:
        np.save(fh, vectors, allow_pickle=False)
    temp.replace(out / "embeddings.npy")
    _json(out / "chunk_ids.json", ids)
    manifest = {
        "index_version": version, "model": model,
        "corpus": {"chunk_path": str(chunk_path), "sha256": corpus_sha, "chunk_count": len(chunks),
                   "rule": "RETRIEVAL_CHUNK_TYPES and table_role not in (parent, figure)"},
        "metadata": metadata, "index_text_format": INDEX_TEXT_FORMAT, "selection_sha256": _digest(ids),
        "truncated_count": len(truncated), "truncated_chunk_ids": truncated,
        "build": {"started_at": started, "finished_at": datetime.now(timezone.utc).isoformat(),
                  "seconds": time.perf_counter()-t0, "device": getattr(embedder, "device", "cpu"),
                  "batch_size": batch_size, "num_threads": getattr(embedder, "num_threads", None),
                  "shard_size": shard_size, "encoding_seconds": encoding_seconds,
                  "encoded_chunk_count": len(chunks)},
        "embeddings_sha256": file_sha256(out / "embeddings.npy"),
        "chunk_ids_sha256": file_sha256(out / "chunk_ids.json"),
    }
    _json(out / "manifest.json", manifest)  # Publication marker, written last.
    return out


class DenseRetriever:
    def __init__(self, chunks: list[dict], embeddings: np.ndarray | None, embedder: Embedder,
                 titles: dict[str, str], statuses: dict[str, str] | None = None,
                 meta: dict | None = None, temporal_metadata: dict[str, dict] | None = None,
                 vector_backend: VectorBackend | None = None):
        if embeddings is None and vector_backend is None:
            raise ValueError("embeddings가 없으면 vector_backend(pgvector)를 지정해야 합니다")
        if embeddings is not None:
            _validate_vectors(embeddings, len(chunks), embedder.dim)
        if len({c["chunk_id"] for c in chunks}) != len(chunks):
            raise ValueError("duplicate chunk_id")
        self.chunks, self.embeddings, self.embedder = chunks, embeddings, embedder
        self.titles, self.statuses = titles, statuses or {}
        self.temporal_metadata = temporal_metadata
        # 점수 계산 방식. 지정하지 않으면 DENSE_VECTOR_BACKEND(기본 numpy)를 따른다.
        self.vector_backend = vector_backend or make_backend(
            embeddings, index_version=(meta or {}).get("index_version"), chunk_ids=[c["chunk_id"] for c in chunks])
        self.meta = {**(meta or {}), "retriever": "dense"}

    @classmethod
    def load(cls, index_dir: Path, *, embedder: Embedder | None = None,
             chunk_path: Path = CS.TEXT_PATH) -> "DenseRetriever":
        index_dir = Path(index_dir)
        try:
            manifest = _read(index_dir / "manifest.json")
            if manifest["index_version"] != index_dir.name:
                raise ValueError("index version does not match directory")
            if manifest["corpus"]["sha256"] != file_sha256(chunk_path):
                raise ValueError("색인이 현재 청크 파일과 다르다")
            for name, key in (("document_registry.csv", "registry_sha256"), ("document_status.csv", "status_sha256")):
                if file_sha256(index_dir / name) != manifest["metadata"][key]:
                    raise ValueError("metadata snapshot hash mismatch")
            for name, key in (("embeddings.npy", "embeddings_sha256"), ("chunk_ids.json", "chunk_ids_sha256")):
                if file_sha256(index_dir / name) != manifest[key]:
                    raise ValueError(f"index file hash mismatch: {name}")
            ids = _read(index_dir / "chunk_ids.json")
            if len(set(ids)) != len(ids) or len(ids) != manifest["corpus"]["chunk_count"] or _digest(ids) != manifest["selection_sha256"]:
                raise ValueError("invalid index chunk IDs")
            is_smoke = bool(re.search(r"-smoke-\d+-[0-9a-f]{12}$", manifest["index_version"]))
            text_format = manifest["index_text_format"]
            if (text_format not in {"ctx-v1", INDEX_TEXT_FORMAT}
                    or _version(manifest["model"], manifest["corpus"]["sha256"], manifest["metadata"], ids,
                                is_smoke, text_format)
                    != manifest["index_version"]):
                raise ValueError("index identity does not match manifest configuration")
            all_chunks = load_index_chunks(chunk_path)
            by_id = {c["chunk_id"]: c for c in all_chunks}
            if not is_smoke and ids != [c["chunk_id"] for c in all_chunks]:
                raise ValueError("full index IDs differ from corpus order")
            chunks = [by_id[cid] for cid in ids]
            temporal_metadata = load_temporal_metadata(index_dir / "document_status.csv")
            vectors = np.load(index_dir / "embeddings.npy", allow_pickle=False)
            _validate_vectors(vectors, len(chunks), manifest["model"]["dim"])
            if embedder is None:
                model = manifest["model"]
                embedder = SentenceTransformerEmbedder(model_name=model["name"], revision=model["revision"],
                                                       max_seq_length=model["max_seq_length"],
                                                       num_threads=manifest["build"].get("num_threads") or 8)
            if _model(embedder) != manifest["model"]:
                raise ValueError("embedder model configuration differs from index")
            obj = cls(chunks, vectors, embedder, load_titles(index_dir / "document_registry.csv"),
                      load_status(index_dir / "document_status.csv"), manifest, temporal_metadata)
            obj.index_dir = index_dir
            obj.article_headings = {c["chunk_id"]: c.get("text") or "" for c in all_chunks
                                    if c.get("chunk_type") == "article"}
            return obj
        except (KeyError, TypeError, OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"invalid index: {index_dir}: {exc}") from exc

    @classmethod
    def from_pgvector(cls, index_version: str | None = None, *, embedder: Embedder | None = None,
                      chunk_path: Path = CS.TEXT_PATH, registry_path: Path = REGISTRY_PATH,
                      status_path: Path = STATUS_PATH, url: str | None = None,
                      manifest: dict | None = None) -> "DenseRetriever":
        """로컬 색인 폴더(embeddings.npy) 없이 Agent DB pgvector의 적재본으로 검색기를 만든다.

        manifest는 dense_index_versions에서 읽는다(이미 읽었으면 넘겨받아 다시 조회하지 않는다). 청크 파일과 data/의 문서 목록·상태 파일이
        적재 당시와 같은지(SHA-256, 줄바꿈 차이는 허용) 확인한 뒤 그 파일을 메타데이터로 쓴다.
        """
        from src.retrieval.vector_backend import PgvectorBackend, agent_database_url, fetch_manifest

        url = url or agent_database_url()
        manifest = manifest or fetch_manifest(index_version, url)
        version = manifest["index_version"]
        try:
            if manifest["corpus"]["sha256"] != file_sha256(chunk_path):
                raise ValueError("pgvector 색인이 현재 청크 파일과 다르다")
            for path, key in ((registry_path, "registry_sha256"), (status_path, "status_sha256")):
                if not _same_text_sha(path, manifest["metadata"][key]):
                    raise ValueError(f"metadata snapshot hash mismatch: {Path(path).name}")
            text_format = manifest["index_text_format"]
            if text_format not in {"ctx-v1", INDEX_TEXT_FORMAT}:
                raise ValueError(f"unsupported index text format: {text_format}")
            all_chunks = load_index_chunks(chunk_path)
            is_smoke = bool(re.search(r"-smoke-\d+-[0-9a-f]{12}$", version))
            if is_smoke:
                stored = PgvectorBackend.stored_chunk_ids(version, url)
                ids = [c["chunk_id"] for c in all_chunks if c["chunk_id"] in stored]  # 빌드도 말뭉치 순서를 따른다
            else:
                ids = [c["chunk_id"] for c in all_chunks]
            if (len(ids) != manifest["corpus"]["chunk_count"] or _digest(ids) != manifest["selection_sha256"]
                    or _version(manifest["model"], manifest["corpus"]["sha256"], manifest["metadata"], ids,
                                is_smoke, text_format) != version):
                raise ValueError("index identity does not match manifest configuration")
            if embedder is None:
                model = manifest["model"]
                embedder = SentenceTransformerEmbedder(model_name=model["name"], revision=model["revision"],
                                                       max_seq_length=model["max_seq_length"],
                                                       num_threads=manifest["build"].get("num_threads") or 8)
            if _model(embedder) != manifest["model"]:
                raise ValueError("embedder model configuration differs from index")
            backend = PgvectorBackend(version, ids, url)  # 적재된 청크 ID 집합이 같은지 확인한다.
            by_id = {c["chunk_id"]: c for c in all_chunks}
            obj = cls([by_id[cid] for cid in ids], None, embedder, load_titles(registry_path),
                      load_status(status_path), manifest, load_temporal_metadata(status_path),
                      vector_backend=backend)
        except (KeyError, TypeError, OSError) as exc:
            raise ValueError(f"invalid pgvector index: {version}: {exc}") from exc
        obj.index_dir = None
        obj.article_headings = {c["chunk_id"]: c.get("text") or "" for c in all_chunks
                                if c.get("chunk_type") == "article"}
        return obj

    @classmethod
    def by_version(cls, index_version: str, root: Path = INDEX_ROOT, **kw):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", index_version) or ".." in index_version:
            raise ValueError("invalid index version")
        path = root / index_version
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("index path escapes index root")
        if not (path / "manifest.json").is_file():
            raise FileNotFoundError(f"INDEX_NOT_FOUND: {index_version}")
        return cls.load(path, **kw)

    @classmethod
    def latest(cls, root: Path = INDEX_ROOT, **kw):
        candidates = []
        for path in root.glob("*/manifest.json"):
            if "-smoke-" in path.parent.name:
                continue
            try:
                finished = datetime.fromisoformat(_read(path)["build"]["finished_at"])
                candidates.append((finished, path.parent.name))
            except (ValueError, KeyError, TypeError):
                continue
        if not candidates:
            raise FileNotFoundError(f"INDEX_NOT_FOUND: no complete full index in {root}")
        return cls.by_version(max(candidates)[1], root, **kw)

    def _candidates(self, scope, current_only, **kw):
        return candidate_indices(self.chunks, self.statuses, scope, current_only,
                                 temporal_metadata=self.temporal_metadata, **kw)

    def _query_vector(self, query):
        vector = np.asarray(self.embedder.encode_query(query))
        _validate_vectors(vector.reshape(1, -1), 1, self.embedder.dim)
        return vector

    def _ranked(self, query, candidates):
        scores = self.vector_backend.scores(self._query_vector(query))
        return sorted(candidates, key=lambda i: (-scores[i], self.chunks[i]["chunk_id"])), scores

    def search(self, query: str, k: int = 10, scope: str = "all", current_only: bool = False,
               *, as_of_date=None, date_policy=None, filters=None, allowed_chunk_ids=None) -> list[SearchHit]:
        validate_k(k)
        candidates = self._candidates(scope, current_only, as_of_date=as_of_date, date_policy=date_policy, filters=filters)
        if allowed_chunk_ids is not None:
            candidates = [i for i in candidates if self.chunks[i]["chunk_id"] in allowed_chunk_ids]
        if not query.strip() or not candidates:
            return []
        top = getattr(self.vector_backend, "top", None)
        if top is not None:  # DB 백엔드는 후보 중 상위 k개만 받아 온다.
            pairs = top(self._query_vector(query), candidates, k)
        else:
            order, scores = self._ranked(query, candidates)
            pairs = [(i, scores[i]) for i in order[:k]]
        return [make_hit(self.chunks[i], rank, score, self.titles, self.statuses,
                         self.temporal_metadata, as_of_date) for rank, (i, score) in enumerate(pairs, start=1)]

    def rank_of(self, query: str, chunk_ids: Iterable[str], scope: str = "all", current_only: bool = False,
                *, as_of_date=None, date_policy=None, filters=None):
        candidates = self._candidates(scope, current_only, as_of_date=as_of_date, date_policy=date_policy, filters=filters)
        if not query.strip() or not candidates:
            return {cid: None for cid in chunk_ids}
        order, scores = self._ranked(query, candidates)
        positions = {self.chunks[i]["chunk_id"]: {"rank": rank, "score": round(float(scores[i]), 4)}
                     for rank, i in enumerate(order, start=1)}
        return {cid: positions.get(cid) for cid in chunk_ids}

    def scope_size(self, scope, current_only=False, *, as_of_date=None, date_policy=None, filters=None):
        return len(self._candidates(scope, current_only, as_of_date=as_of_date, date_policy=date_policy, filters=filters))
