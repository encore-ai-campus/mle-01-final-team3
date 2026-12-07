"""완성된 NumPy dense 색인을 Agent DB의 pgvector 표에 적재한다.

다시 임베딩하지 않고 tmp/retrieval/dense/<버전>/embeddings.npy를 그대로 올린다.
표(dense_index_versions, chunk_embeddings)와 vector 확장은 미리 만들어 두어야 한다.
한 트랜잭션으로 넣으므로 중간에 실패하면 아무것도 남지 않는다.

  python scripts/load_pgvector_index.py --dry-run          # 최신 전체 색인 확인만
  python scripts/load_pgvector_index.py                    # 최신 전체 색인 적재
  python scripts/load_pgvector_index.py --index-dir <경로>  # 특정 색인 적재
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.retrieval.bm25_retriever import file_sha256  # noqa: E402
from src.retrieval.dense_index import INDEX_ROOT  # noqa: E402
from src.retrieval.vector_backend import agent_database_url, vector_literal  # noqa: E402


def latest_full_index(root: Path = INDEX_ROOT) -> Path:
    candidates = []
    for path in root.glob("*/manifest.json"):
        if "-smoke-" in path.parent.name:
            continue
        finished = json.loads(path.read_text(encoding="utf-8"))["build"]["finished_at"]
        candidates.append((finished, path.parent))
    if not candidates:
        raise FileNotFoundError(f"완성된 전체 색인이 없습니다: {root}")
    return max(candidates)[1]


def read_index(index_dir: Path):
    """manifest의 해시로 파일이 온전한지 확인하고 (manifest, chunk_ids, vectors)를 돌려준다."""
    manifest = json.loads((index_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest["index_version"] != index_dir.name:
        raise ValueError("색인 폴더 이름과 manifest의 index_version이 다릅니다")
    for name, key in (("embeddings.npy", "embeddings_sha256"), ("chunk_ids.json", "chunk_ids_sha256")):
        if file_sha256(index_dir / name) != manifest[key]:
            raise ValueError(f"색인 파일이 manifest와 다릅니다: {name}")
    ids = json.loads((index_dir / "chunk_ids.json").read_text(encoding="utf-8"))
    vectors = np.load(index_dir / "embeddings.npy", allow_pickle=False)
    dim = manifest["model"]["dim"]  # 표의 vector(1024)와 다르면 DB가 거부한다.
    if vectors.dtype != np.float32 or vectors.shape != (len(ids), dim) or len(set(ids)) != len(ids):
        raise ValueError(f"색인 모양이 manifest와 맞지 않습니다: {vectors.dtype} {vectors.shape}, 청크 {len(ids)}개")
    return manifest, ids, vectors


def copy_rows(cur, version, ids, vectors, batch=2000):
    for start in range(0, len(ids), batch):
        buf = io.StringIO()
        for cid, vec in zip(ids[start:start + batch], vectors[start:start + batch]):
            if any(ch in cid for ch in "\t\n\\"):
                raise ValueError(f"COPY에 쓸 수 없는 문자가 든 chunk_id: {cid!r}")
            buf.write(f"{version}\t{cid}\t{vector_literal(vec)}\n")
        buf.seek(0)
        cur.copy_expert("COPY chunk_embeddings (index_version, chunk_id, embedding) FROM STDIN", buf)
        print(f"  {min(start + batch, len(ids))}/{len(ids)}", flush=True)


def load(index_dir: Path, url: str, *, replace: bool = False) -> str:
    import psycopg2
    from psycopg2.extras import Json

    manifest, ids, vectors = read_index(index_dir)
    version = manifest["index_version"]
    conn = psycopg2.connect(url)
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM chunk_embeddings WHERE index_version = %s", (version,))
            stored = cur.fetchone()[0]
            cur.execute("SELECT 1 FROM dense_index_versions WHERE index_version = %s", (version,))
            exists = cur.fetchone() is not None
            if exists and not replace:
                if stored == len(ids):
                    print(f"이미 적재됨: {version} ({stored}개)")
                    return "skipped"
                raise ValueError(f"{version}이 {stored}개만 적재돼 있습니다. --replace로 다시 넣으세요.")
            cur.execute("DELETE FROM chunk_embeddings WHERE index_version = %s", (version,))
            cur.execute("DELETE FROM dense_index_versions WHERE index_version = %s", (version,))
            cur.execute("INSERT INTO dense_index_versions (index_version, manifest) VALUES (%s, %s)",
                        (version, Json(manifest)))
            copy_rows(cur, version, ids, vectors)
            cur.execute("SELECT count(*) FROM chunk_embeddings WHERE index_version = %s", (version,))
            if cur.fetchone()[0] != len(ids):
                raise RuntimeError("적재 후 개수가 색인과 다릅니다")
    finally:
        conn.close()
    print(f"적재 완료: {version} ({len(ids)}개)")
    return "loaded"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--index-dir", type=Path, help="적재할 색인 폴더(기본: 최신 전체 색인)")
    ap.add_argument("--replace", action="store_true", help="같은 버전이 이미 있으면 지우고 다시 넣는다")
    ap.add_argument("--dry-run", action="store_true", help="DB에 접속하지 않고 색인 파일만 확인한다")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    index_dir = args.index_dir or latest_full_index()
    manifest, ids, _ = read_index(index_dir)
    print(f"색인: {manifest['index_version']} ({len(ids)}개, {manifest['model']['name']})")
    if args.dry_run:
        print("확인만 했습니다(--dry-run). DB에는 아무것도 넣지 않았습니다.")
        return 0
    t0 = time.perf_counter()
    load(index_dir, agent_database_url(), replace=args.replace)
    print(f"{time.perf_counter() - t0:.1f}초")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
