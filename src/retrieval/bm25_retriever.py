"""BM25 검색기 최소 경로: 텍스트 청크 → Kiwi 토큰 → BM25 → 출처가 붙은 결과.

- 색인 대상: chunk_store.iter_retrieval_chunks() (법령·고시·해설서·사례 텍스트 청크, 레코드 제외)
- 색인 텍스트 = 문맥 머리말(문서 제목·조 제목·source_span) + 청크 본문.
  법령 호·항 청크는 본문이 짧고("3. 건강기능식품이 아닌 것을…") 법령명·조항 번호가 없어서
  "어떤 조항 위반인가" 같은 질의와 연결되지 않는다. 원본 청크는 바꾸지 않고 색인에만 붙인다.
- 토큰: Kiwi 형태소 중 체언·용언 어간·어근·외국어·한자·숫자만 남긴다(조사·어미 제거).
- 토큰 결과는 청크 파일 sha256 + 토크나이저 설정으로 캐시한다(tmp/retrieval/).
"""
from __future__ import annotations

import csv
import hashlib
import pickle
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from rank_bm25 import BM25Okapi

from src.data_chunking import chunk_store as CS

ROOT = CS.ROOT
REGISTRY_PATH = CS.CHUNK_DIR / "document_registry.csv"
CACHE_DIR = ROOT / "tmp" / "retrieval"

KEEP_TAG_PREFIXES = ("NN", "VV", "VA", "XR", "SL", "SH", "SN")
TOKENIZER_VERSION = "kiwi-0.23.2:" + ",".join(KEEP_TAG_PREFIXES) + ":ctx-v1"
SNIPPET_CHARS = 200

_ARTICLE_ID = re.compile(r"^(?P<doc>[^:]+):(?P<art>A\d+)")

# 검색 범위. 법령 = 법률·시행령·시행규칙·고시(현행·과거·시행예정 포함) 원문이 있는 폴더.
# 그 밖(해설서·사례집·안내서 등)은 reference.
LAW_PATH_MARKERS = ("data/data_parsing/law/", "/법령_고시/", "data/data_parsing/00_공통_표시광고")
SCOPES = ("all", "law", "reference")


def is_law_chunk(chunk: dict) -> bool:
    path = (chunk.get("source_path") or "").replace("\\", "/")
    return any(m in path for m in LAW_PATH_MARKERS)


def in_scope(chunk: dict, scope: str) -> bool:
    if scope == "all":
        return True
    if scope == "law":
        return is_law_chunk(chunk)
    if scope == "reference":
        return not is_law_chunk(chunk)
    raise ValueError(f"알 수 없는 scope: {scope} (가능: {SCOPES})")


# ---------------------------------------------------------------- 토큰화
class KiwiTokenizer:
    def __init__(self) -> None:
        from kiwipiepy import Kiwi  # 무거운 import 는 실제로 쓸 때만

        self._kiwi = Kiwi()

    def _keep(self, tokens) -> list[str]:
        return [t.form.lower() for t in tokens if t.tag.startswith(KEEP_TAG_PREFIXES)]

    def __call__(self, text: str) -> list[str]:
        return self._keep(self._kiwi.tokenize(text))

    def batch(self, texts: Iterable[str]) -> list[list[str]]:
        return [self._keep(toks) for toks in self._kiwi.tokenize(texts)]


# ---------------------------------------------------------------- 색인 텍스트
def load_titles(path: Path = REGISTRY_PATH) -> dict[str, str]:
    """document_id → '제목 (판번호)'. 레지스트리가 없으면 빈 dict."""
    if not path.exists():
        return {}
    titles: dict[str, str] = {}
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            title = (row.get("title") or "").strip()
            version = (row.get("version") or "").strip()
            if title:
                titles[row["document_id"]] = f"{title} ({version})" if version else title
    return titles


def document_title(chunk: dict, titles: dict[str, str]) -> str:
    title = titles.get(chunk.get("document_id", ""))
    if title:
        return title
    return Path(chunk.get("source_path") or "").stem


def article_key(chunk_id: str) -> str | None:
    m = _ARTICLE_ID.match(chunk_id)
    return f"{m['doc']}:{m['art']}" if m else None


def context_header(chunk: dict, titles: dict[str, str], article_headings: dict[str, str]) -> str:
    parts = [document_title(chunk, titles)]
    key = article_key(chunk["chunk_id"])
    heading = article_headings.get(key) if key else None
    if heading and key != chunk["chunk_id"]:
        parts.append(heading)
    if chunk.get("article") is not None and chunk.get("source_span"):
        parts.append(chunk["source_span"])
    return " | ".join(p for p in parts if p)


def index_text(chunk: dict, titles: dict[str, str], article_headings: dict[str, str]) -> str:
    return f"{context_header(chunk, titles, article_headings)}\n{chunk.get('text') or ''}"


# ---------------------------------------------------------------- 결과
@dataclass
class SearchHit:
    rank: int
    score: float
    chunk_id: str
    chunk_type: str
    document_title: str
    source_span: str | None
    source_path: str | None
    source_page: int | None
    text: str
    snippet: str = field(default="")
    doc_status: str | None = None

    def to_dict(self, *, with_text: bool = False) -> dict:
        d = {
            "rank": self.rank,
            "score": round(self.score, 4),
            "chunk_id": self.chunk_id,
            "chunk_type": self.chunk_type,
            "document_title": self.document_title,
            "source_span": self.source_span,
            "source_page": self.source_page,
            "source_path": self.source_path,
            "doc_status": self.doc_status,
            "snippet": self.snippet,
        }
        if with_text:
            d["text"] = self.text
        return d


# ---------------------------------------------------------------- 검색기
class BM25Retriever:
    def __init__(self, chunks: list[dict], tokens: list[list[str]], titles: dict[str, str],
                 tokenizer: KiwiTokenizer, meta: dict | None = None,
                 statuses: dict[str, str] | None = None) -> None:
        if len(chunks) != len(tokens):
            raise ValueError("chunks 와 tokens 길이가 다르다")
        self.chunks = chunks
        self.titles = titles
        self.tokenizer = tokenizer
        self.meta = meta or {}
        self._tokens = tokens
        # 범위별 청크 인덱스(점수는 전체 코퍼스 IDF 로 계산하고, 결과만 범위로 거른다)
        self._scope_idx = {s: [i for i, c in enumerate(chunks) if in_scope(c, s)] for s in SCOPES}
        # document_id → 효력 상태(document_status.csv). current_only 필터에 쓴다
        self.statuses = statuses or {}
        self._current_idx: dict[str, list[int]] = {}
        self.bm25 = BM25Okapi(tokens)

    # ---- 생성
    @classmethod
    def from_chunks(cls, chunks: list[dict], *, titles: dict[str, str] | None = None,
                    tokenizer: KiwiTokenizer | None = None, meta: dict | None = None,
                    statuses: dict[str, str] | None = None) -> "BM25Retriever":
        titles = titles if titles is not None else {}
        tokenizer = tokenizer or KiwiTokenizer()
        headings = {c["chunk_id"]: c.get("text") or "" for c in chunks if c.get("chunk_type") == "article"}
        texts = [index_text(c, titles, headings) for c in chunks]
        return cls(chunks, tokenizer.batch(texts), titles, tokenizer, meta, statuses)

    @classmethod
    def from_store(cls, *, chunk_path: Path = CS.TEXT_PATH, use_cache: bool = True,
                   cache_dir: Path = CACHE_DIR) -> "BM25Retriever":
        """text_chunks.jsonl 전체로 색인. 토큰은 (파일 sha256, 토크나이저 설정) 기준으로 캐시."""
        sha = file_sha256(chunk_path)
        chunks = list(CS.iter_chunks(chunk_types=CS.RETRIEVAL_CHUNK_TYPES, source=chunk_path))
        from src.retrieval.document_status import STATUS_PATH, load_status  # 순환 import 회피

        titles = load_titles()
        statuses = load_status()
        tokenizer = KiwiTokenizer()
        meta = {"chunk_path": _rel(chunk_path), "chunk_sha256": sha, "chunk_count": len(chunks),
                "tokenizer": TOKENIZER_VERSION, "cache_hit": False,
                "document_status": {"path": _rel(STATUS_PATH), "sha256": file_sha256(STATUS_PATH)}
                if STATUS_PATH.exists() else None}

        cache = cache_dir / f"bm25_tokens_{sha[:16]}_{hashlib.sha1(TOKENIZER_VERSION.encode()).hexdigest()[:8]}.pkl"
        if use_cache and cache.exists():
            with cache.open("rb") as fh:
                saved = pickle.load(fh)
            if saved.get("chunk_ids") == [c["chunk_id"] for c in chunks]:
                meta["cache_hit"] = True
                return cls(chunks, saved["tokens"], titles, tokenizer, meta, statuses)

        retriever = cls.from_chunks(chunks, titles=titles, tokenizer=tokenizer, meta=meta, statuses=statuses)
        if use_cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            with cache.open("wb") as fh:
                pickle.dump({"chunk_ids": [c["chunk_id"] for c in chunks],
                             "tokens": retriever.bm25_tokens}, fh)
        return retriever

    @property
    def bm25_tokens(self) -> list[list[str]]:
        # rank_bm25 는 원 토큰을 보관하지 않으므로 캐시 저장용으로 따로 들고 있다
        return self._tokens

    # ---- 검색
    def _candidates(self, scope: str, current_only: bool) -> list[int]:
        if scope not in self._scope_idx:
            raise ValueError(f"알 수 없는 scope: {scope} (가능: {SCOPES})")
        if not current_only:
            return self._scope_idx[scope]
        if not self.statuses:
            raise ValueError("current_only 를 쓰려면 문서 상태표가 필요하다: "
                             "python -m src.retrieval.document_status build")
        if scope not in self._current_idx:
            from src.retrieval.document_status import FILTERED_OUT_BY_CURRENT

            self._current_idx[scope] = [
                i for i in self._scope_idx[scope]
                if self.statuses.get(self.chunks[i].get("document_id", "")) not in FILTERED_OUT_BY_CURRENT]
        return self._current_idx[scope]

    def _ranked(self, scores, scope: str, current_only: bool = False) -> list[int]:
        return sorted(self._candidates(scope, current_only), key=lambda i: (-scores[i], i))

    def scope_size(self, scope: str, current_only: bool = False) -> int:
        return len(self._candidates(scope, current_only))

    def rank_of(self, query: str, chunk_ids: Iterable[str], scope: str = "all",
                current_only: bool = False) -> dict[str, dict | None]:
        """범위 내 전체 순위에서 지정 청크의 순위·점수(top-k 밖 진단용). 범위 밖·없는 chunk_id 는 None."""
        scores = self.bm25.get_scores(self.tokenizer(query))
        order = self._ranked(scores, scope, current_only)
        pos = {self.chunks[i]["chunk_id"]: (n, i) for n, i in enumerate(order, start=1)}
        out: dict[str, dict | None] = {}
        for cid in chunk_ids:
            if cid in pos:
                n, i = pos[cid]
                out[cid] = {"rank": n, "score": round(float(scores[i]), 4)}
            else:
                out[cid] = None
        return out

    def search(self, query: str, k: int = 10, scope: str = "all", current_only: bool = False) -> list[SearchHit]:
        """scope: all(전체) | law(법률·시행령·시행규칙·고시 원문) | reference(해설서·사례 등).

        current_only: 문서 상태가 past(과거)·scheduled(시행예정)인 청크를 뺀다. 참고자료·unknown 은 남긴다.
        """
        q_tokens = self.tokenizer(query)
        if not q_tokens:
            return []
        scores = self.bm25.get_scores(q_tokens)
        # 점수 0(질의 토큰이 하나도 안 겹침)은 근거가 아니므로 돌려주지 않는다
        order = [i for i in self._ranked(scores, scope, current_only)[:k] if scores[i] > 0]
        hits = []
        for rank, i in enumerate(order, start=1):
            c = self.chunks[i]
            text = c.get("text") or ""
            hits.append(SearchHit(
                rank=rank, score=float(scores[i]), chunk_id=c["chunk_id"], chunk_type=c.get("chunk_type", ""),
                document_title=document_title(c, self.titles), source_span=c.get("source_span"),
                source_path=c.get("source_path"), source_page=c.get("source_page"), text=text,
                snippet=re.sub(r"\s+", " ", text)[:SNIPPET_CHARS],
                doc_status=self.statuses.get(c.get("document_id", ""))))
        return hits


# ---------------------------------------------------------------- 유틸
def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()
