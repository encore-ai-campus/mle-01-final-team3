"""Reciprocal rank fusion of lexical and dense rankings."""
from dataclasses import replace

from src.retrieval.bm25_retriever import BM25Retriever, SearchHit, validate_k
from src.retrieval.dense_index import DenseRetriever

RRF_K = 60
FUSION_DEPTH = 100


def rrf_fuse(rankings: dict[str, list[SearchHit]], k=10, rrf_k=RRF_K) -> list[SearchHit]:
    validate_k(k)
    validate_k(rrf_k)
    scores, originals, components, pairs, methods = {}, {}, {}, {}, {}
    details = {}
    for name, hits in rankings.items():
        seen = set()
        for rank, hit in enumerate(hits, start=1):
            cid = hit.chunk_id
            if cid in seen:
                raise ValueError(f"duplicate chunk in {name} ranking: {cid}")
            seen.add(cid)
            scores[cid] = scores.get(cid, 0.0) + 1 / (rrf_k + rank)
            originals.setdefault(cid, hit)
            pairs.setdefault(cid, set()).update(hit.graph_pairs)
            details.setdefault(cid, set()).update(hit.graph_pair_details)
            methods.setdefault(cid, set()).update(hit.retrieval_methods or (name,))
            components.setdefault(cid, {})[name] = {"rank": rank, "score": hit.score}
    order = sorted(scores, key=lambda cid: (-scores[cid], cid))[:k]
    return [replace(originals[cid], rank=rank, score=scores[cid], components=components[cid],
                    graph_pairs=tuple(sorted(pairs[cid])), retrieval_methods=tuple(sorted(methods[cid])),
                    graph_pair_details=tuple(sorted(details[cid], key=lambda d: (d[0],d[1],d[2] or '',d[3] or ''))))
            for rank, cid in enumerate(order, start=1)]


class FusedRetriever:
    def __init__(self, bm25: BM25Retriever, dense: DenseRetriever, depth=FUSION_DEPTH):
        validate_k(depth)
        lexical = {c["chunk_id"]: c for c in bm25.chunks}
        semantic = {c["chunk_id"]: c for c in dense.chunks}
        if lexical != semantic:
            raise ValueError("BM25 and Dense chunk corpora differ")
        if (bm25.statuses != dense.statuses or bm25.temporal_metadata != dense.temporal_metadata
                or bm25.titles != dense.titles):
            raise ValueError("BM25 and Dense metadata snapshots differ")
        self.bm25, self.dense, self.depth = bm25, dense, depth
        self.chunks = dense.chunks
        self.statuses, self.temporal_metadata = dense.statuses, dense.temporal_metadata
        self.titles = dense.titles
        self.meta = {"retriever": "fused", "bm25": bm25.meta, "dense": dense.meta}

    @classmethod
    def from_dense(cls, dense: DenseRetriever, *, depth=FUSION_DEPTH):
        from src.retrieval.bm25_retriever import TOKENIZER_VERSION

        bm25 = BM25Retriever.from_chunks(
            dense.chunks, titles=dense.titles, statuses=dense.statuses, temporal_metadata=dense.temporal_metadata,
            article_headings=getattr(dense, "article_headings", None),
            meta={"retriever": "bm25", "tokenizer": TOKENIZER_VERSION,
                  "chunk_count": len(dense.chunks), "chunk_sha256": dense.meta.get("corpus", {}).get("sha256"),
                  "metadata": dense.meta.get("metadata"), "snapshot_index_version": dense.meta.get("index_version")})
        return cls(bm25, dense, depth)

    def search(self, query, k=10, scope="all", current_only=False, *, as_of_date=None, date_policy=None,
               filters=None, allowed_chunk_ids=None):
        validate_k(k)
        kw = dict(scope=scope, current_only=current_only, as_of_date=as_of_date,
                  date_policy=date_policy, filters=filters, allowed_chunk_ids=allowed_chunk_ids)
        depth = max(self.depth, k)
        return rrf_fuse({"bm25": self.bm25.search(query, depth, **kw),
                         "dense": self.dense.search(query, depth, **kw)}, k=k)

    def rank_of(self, query, chunk_ids, scope="all", current_only=False, *, as_of_date=None, date_policy=None, filters=None):
        hits = self.search(query, self.depth, scope, current_only, as_of_date=as_of_date,
                           date_policy=date_policy, filters=filters)
        ranks = {h.chunk_id: {"rank": h.rank, "score": round(h.score, 4)} for h in hits}
        return {cid: ranks.get(cid) for cid in chunk_ids}

    def scope_size(self, scope, current_only=False, *, as_of_date=None, date_policy=None, filters=None):
        return self.dense.scope_size(scope, current_only, as_of_date=as_of_date, date_policy=date_policy, filters=filters)
